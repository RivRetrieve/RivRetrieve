# Germany (Bavaria) LfU GKD Bayern (`de_bayern`): station catalogue and metadata

Establish Step 2 of the `de_bayern` provider port: a reproducible, network-free
catalogue builder, approved packaged format-v3 catalogue artifacts, descriptive
station metadata, and `CatalogueOnly` registration supporting offline discovery
of the Step 1 scope.

Verified completion of the Step 2 work below completes
[#1220](https://github.com/RivRetrieve/RivRetrieve/issues/1220), Step 2 of
[Program #876](https://github.com/RivRetrieve/RivRetrieve/issues/876) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
[Step 1 vision](2026-12-04-de-bayern-source-scope-and-access.md)
([#1219](https://github.com/RivRetrieve/RivRetrieve/issues/1219)).

In `RivRetrieve/RivRetrieve`, target `port/de-bayern` as the base branch for
all PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's own `main` branch and archive intake conventions.
Treat earlier exploratory leads in #876 and the superseded single-PR run
(#1212, #1217) strictly as leads to verify against genuine retained responses.

## Inputs, evidence audit, and private archive reconciliation

Build the canonical catalogue offline from verified retained originals only,
with zero live HTTP calls during catalogue generation:

1. **Start from verified Step 1 collections:**
   - `de_bayern-access-2026-12-04-v1` (release `469035262`: `robots.txt`,
     `/de/impressum`, all three `/de/fluesse/{abfluss,wasserstand,wassertemperatur}`
     map index pages, and Step 1 witnesses).
   - `de_bayern-access-2026-12-04-v2` (release `469769810`: supplemental
     read-only `wasserstand` `/download` witnesses).
2. **Audit `de_bayern-catalogue-2026-12-04-v1` before use:**
   - The superseded run already archived `de_bayern-catalogue-2026-12-04-v1`
     (release `469142265`, 749 live HTML pages captured `2026-12-04`: `156`
     water-temperature `/download?wertart=tmw` pages and `593` station
     *Stammdaten* pages).
   - Audit intake integrity (release pins, manifest/member digests, and
     receipts), verify `0` `robots.txt`-disallowed URLs across all 749
     receipts, and verify a 100% match against the eligible station universe
     derived from Step 1's `fluesse-map-*` originals (plus all `156` WT
     `/download?wertart=tmw` entries).
   - Preserve `de_bayern-catalogue-2026-12-04-v1` and all other existing
     collections intact without deleting or overwriting; if any station page or
     witness is missing, unverified, or contradicted, capture only those items
     into a new collection identity through archive intake at polite pacing
     (`DEFAULT_SERVICE_POLICY`, `>= 1.0 s`, serial).
3. **Rebuild `native.parquet` and reconcile private declarations cleanly:**
   - Generate `native.parquet` from scratch using the Step 2 builder on
     `port/de-bayern` rather than adopting the superseded native table blindly
     (minting a fresh native collection if bytes or schema differ from
     `de_bayern-catalogue-native-2026-12-04-v1`).
   - Reconcile `declarations/de_bayern/catalogue.json` (which currently pins
     the deleted superseded commit `85f77edc`), add `de_bayern`'s reviewed
     station-metadata entry to `declarations/station_metadata/review.json`, and
     align private archive bindings/tests to the real `port/de-bayern`
     revisions and audited Step 1–2 collections.

## Station universe, identity, and native routing

Apply Step 1's settled eligibility boundary to the audited `2026-12-04`
originals:

- **Eligibility:** Admit only download-enabled river gauges — `dl == "2"` on
  `/de/fluesse/abfluss`, `dl == "2"` and `v == "W"` on `/de/fluesse/wasserstand`
  (defensively excluding the two `v == "S"` gauges `11606353` *Balzhausen HRB
  Becken* and `13134055` *Kissing / Auensee* even beyond `dl == "2"`), and
  exhaustively verified download-enabled via `/download?wertart=tmw` across all
  `156` `/de/fluesse/wassertemperatur` entries (confirming whether all `156`
  or a subset are download-enabled). Include eligible `(virtuell)` discharge
  gauges and cross-border river gauges; exclude `dl != "2"`, `v == "S"`,
  non-river GKD themes, and the INSPIRE shapefile.
- **`station_id`:** Use the native 8-digit station identifier string (`p` in
  `LfUMap.init`) exactly as published, keeping it as a string so any leading
  zeros survive.
- **Per-`(station, product)` route paths:** Retain each quantity's exact
  `{region}/{slug}-{id}` path segment from its own map index as native fields
  in `native.parquet`. Never synthesize slugs from station names across
  quantities (Step 1 verified `10091008` uses `passau-10091008` for
  `wasserstand` vs. `passau-donau-10091008` for `wassertemperatur`).

## Coordinates and CRS

Map `lat` and `lon` from `LfUMap.init` to `latitude` and `longitude` in
`stations.parquet`:

- **Strict CRS rule (matching `ie_epa` #1106; tightens Step 1's shorthand
  `EPSG:4326` note):** Inspect GKD Bayern's map scripts and published
  documentation during Step 2 (retaining any cited publisher page/script
  through archive intake if relied upon). Publish `crs = "EPSG:4326"` **only**
  when a GKD publisher document explicitly states the coordinate reference
  system of those station coordinates — a web-map display projection (such as
  Leaflet's default) alone does not justify the label. Otherwise publish
  `crs = "unknown"` while keeping `latitude` and `longitude` unchanged (and
  record `STATION_CATALOGUE_ORIGINS["crs"]` using `Withheld()`, or
  `NotPublished(Evidence(...))` if citing a specific silent publisher page,
  rather than `Documented(...)`).
- Record the CRS check result (and, as context only, any comparison with
  *Stammdaten* `ETRS89 / UTM Zone 32N` grid coordinates) in the continuing
  private research record.

## Products, availability, and published record dates

- **12 Step 1 products (`products.parquet`) and minimal Step 2 `source_describer`:**
  - Declare the 12 products covering discharge (`observed_property = "discharge"`,
    canonical `unit = "m3/s"`), stage (`observed_property = "stage"`, canonical
    `unit = "m"`), and river water temperature
    (`observed_property = "water_temperature"`, canonical `unit = "degC"`; note
    that `PhysicalFacts.quantity` and `rr.find(quantity=...)` use
    `"temperature"`), across daily (`mean`, `max`, `min` from
    `jahreswerte/tabelle`) and sub-daily (`einzelwerte` from
    `messwerte/tabelle`).
  - Leave Step 3 physical facts (`frequency`, `statistic`, `period_type`,
    `period_anchor`) as `"unknown"` in `products.parquet` until Step 3
    ([#1221](https://github.com/RivRetrieve/RivRetrieve/issues/1221)) establishes
    and certifies them.
  - Because `build_catalogue_metadata` in `catalogues/publication.py` requires
    an explicit `source_describer` / `source_descriptions` whenever
    `products.parquet` is non-empty, supply a minimal catalogue-level
    `source_describer` in Step 2 (following `za_dws` or
    `generic_source_descriptions`, populating only the established quantity and
    leaving Step 3 `PhysicalFacts` fields `NOT_ESTABLISHED`) so
    `source_series.parquet`, `physical_facts.parquet`, and
    `series_claims.parquet` publish cleanly without pre-empting Step 3.
- **Availability (`station_products.parquet`):** Emit full `station × product`
  rows across all admitted stations and the 12 products:
  - **`available`:** The station is eligible for that quantity under the Step 1
    rule (present with `dl == "2"` on `abfluss`, `dl == "2"` and `v == "W"` on
    `wasserstand`, or verified download-enabled on `/download` for
    `wassertemperatur`).
  - **`unknown`:** The station is absent from that quantity's eligible listing
    (with an explicit `availability_reason` distinguishing absent quantity from
    non-download-enabled `dl != "2"` exclusion where relevant).
  - **`unavailable`:** Not used, since GKD Bayern does not publish a binding
    non-existence claim for excluded or absent series.
- **Published record dates and deterministic catalogue dates:**
  - Leave `published_record_start_date` and `published_record_end_date` `null`
    uniformly across all 12 products in Step 2 (avoiding asymmetric WT-only
    dates and avoiding >1,000 extra live Q/W `/download` requests).
  - Derive both `last_catalogue_check` and `catalogue_version` deterministically
    from the retained capture date(s) recorded in `native.parquet` (e.g.,
    `2026-12-04`, or the latest retained capture date if a supplemental
    collection is minted); no build clock enters the descriptor
    ([docs/catalogue-provenance.md](../../docs/catalogue-provenance.md)).

## Descriptive station metadata (`station_metadata.parquet`)

Publish descriptive metadata through RivRetrieve's shared station-metadata path
([docs/station-metadata.md](../../docs/station-metadata.md)):

- **`station_name`:** Native station name (`n` from `LfUMap.init` / *Stammdaten*).
  Note that under `docs/station-metadata.md`, emitting more than one distinct
  nonblank `station_name` value for a station (e.g. `10091008` *Passau* vs.
  *Passau-Donau*) makes the scalar summary `station_name` `null` (preserving
  both only in `view="source"`), whereas selecting one canonical hydrometric
  field keeps scalar `station_name` populated.
- **`water_body_name`:** `Gewässer` (`g` / *Stammdaten*).
- **`drainage_area`:** `Einzugsgebiet` (`km²`) from hydrometric
  (`wasserstand`/`abfluss`) *Stammdaten*.
- **`elevation`:** `Pegelnullpunktshöhe` (`m`) with its verbatim published
  datum label (e.g. `m NHN (DHHN2016)`, `m NN (DHHN12)`, `m NN (Alt_System)`)
  from hydrometric *Stammdaten*. **Withhold `Geländehöhe`** on
  water-temperature-only stations (`no_metadata`) so gauge-zero height is never
  mixed with ground elevation.
- **HTML extraction, placeholder normalization, and custom projection:**
  - Prefer hydrometric (`wasserstand`, else `abfluss`) *Stammdaten* over
    `wassertemperatur` *Stammdaten* for stations appearing in both, using
    `wassertemperatur` *Stammdaten* only for water-temperature-only stations.
  - During HTML-to-`native.parquet` extraction, parse both `Einzugsgebiet` and
    `Pegelnullpunktshöhe` symmetrically from German decimal commas and
    thousands separators (handling catchments `>= 1.000 km²` and Alpine gauges
    `>= 1.000 m`) into typed `Float64` columns with `"--"` mapped to `None`,
    while retaining the raw verbatim HTML strings alongside in `native.parquet`.
    Review this `"--"` → `source_null` normalization in
    `declarations/station_metadata/review.json` and disclose it in
    `STATION_METADATA_NOTICE` (which feeds `croissant.json`).
  - Supply an explicit custom `project_station_metadata` (passed via
    `station_metadata=` and `metadata_implementation=` to
    `build_catalogue_metadata()`, following `at_ehyd/station_metadata.py`, and
    declared in `CATALOGUE_BUILD_DECLARATIONS` / `catalogue.json`) to emit the
    hydrometric (`value` / `source_null`) vs. water-temperature-only
    (`no_metadata` for `drainage_area` and `elevation`) partition.
  - Retain additional useful *Stammdaten* fields (such as `Betreiber`,
    `Ostwert`/`Nordwert`, `Flusskilometer`, `Gemeinde`, `Landkreis`, and raw
    `Einzugsgebiet` / `Pegelnullpunktshöhe` strings) in `native.parquet` for
    Step 3/7 use.

## Provider registration, format-v3 artifacts, and terms

- **Registration and mandatory `--logic-only` enrollments on `port/de-bayern`:**
  - Register `de_bayern` as `CatalogueOnly` in
    `src/rivretrieve/_internal/providers/de_bayern/declaration.py`, including a
    minimal `catalogue_capture` `PublisherServicePolicy` for
    `https://www.gkd.bayern.de` (`DEFAULT_SERVICE_POLICY`, matching
    `za_dws/declaration.py`) as required by `tests/test_provider_service_policies.py`
    for all `BUILTIN_PROVIDER_IDS`.
  - Enroll `de_bayern` in `BUILTIN_PROVIDER_IDS`
    (`src/rivretrieve/_internal/provider_manifest.py`) and
    `ORIGIN_GATE_ENROLLED_PROVIDERS`
    (`src/rivretrieve/_internal/catalogue_origins.py`), regenerate
    `docs/_generated/reference-tables.md` via `scripts/generate_reference.py`,
    and update any shared contract tests (such as `test_provider_service_policies.py`,
    discovery, catalogue, metadata, documentation, and packaging checks)
    required for `uv run pytest --logic-only` to pass. Leave the full user
    guide for Step 7 ([#1225](https://github.com/RivRetrieve/RivRetrieve/issues/1225)).
- **Packaged format-v3 artifacts:** Commit the complete generated catalogue
  under `src/rivretrieve/_internal/providers/de_bayern/catalogue/`:
  `format.json` (with `provenance_sha256`), `provider.json`, `products.parquet`,
  `stations.parquet`, `station_products.parquet`, `source_series.parquet`,
  `physical_facts.parquet`, `series_claims.parquet`, `station_metadata.parquet`,
  `provenance.json`, all five `provenance_*.parquet` relation tables, and
  `croissant.json`.
- **Provider metadata, terms, and provenance parity:**
  - Populate `ProviderInfoCatalog` fields for `CatalogueOnly`
    (`live_stations=False`, `live_products=False`, `live_station_products=False`,
    `bulk_observations` matching existing `CatalogueOnly` conventions, and
    `catalogue_version` derived from the retained capture date).
  - `provider.json` must match `verified_catalogue_terms` verbatim using the
    German `SourceStatement.exact_text` recorded from Step 1's retained
    `/de/impressum` original:
    - `license`: `"Namensnennung 4.0 International (CC BY 4.0)"`
      (`https://creativecommons.org/licenses/by/4.0/deed.de`)
    - `citation`: `"Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de"`

## Open to engineering discretion and boundaries left to later Efforts

- **Left to the Step 2 implementing agent:** Exact `product_id` strings,
  `availability_reason` wording, exact `native.parquet` column layout, choice
  of single canonical hydrometric name vs. multi-field native names for gauges
  such as `10091008` (*Passau* vs. *Passau-Donau*), and minimal placeholder
  documentation if required by existing docs/reference tests.
- **Explicitly out of Step 2 scope:**
  - **Step 3 ([#1221](https://github.com/RivRetrieve/RivRetrieve/issues/1221)):**
    Certified `SourceIdentity`, `PhysicalFacts` (`frequency`, `statistic`,
    `temporal_support`, vertical-datum series semantics), sub-daily
    cadence/time-zone/DST verification, and `de_bayern.series` annotations.
  - **Step 4 ([#1222](https://github.com/RivRetrieve/RivRetrieve/issues/1222)):**
    Request planning, windowing, HTML observation table parsing, and error/DST
    retrieval behavior.
  - **Step 5 ([#1223](https://github.com/RivRetrieve/RivRetrieve/issues/1223)):**
    Upgrading `declaration.py` from `CatalogueOnly` to `LiveStages` and wiring
    runtime fetch/parse stages.
  - **Steps 6–8 ([#1224](https://github.com/RivRetrieve/RivRetrieve/issues/1224)–[#1226](https://github.com/RivRetrieve/RivRetrieve/issues/1226)):**
    Full retrieval verification (`CAMELS-DE`, historical reach), complete user
    documentation, and Step 8 manual review before merging `port/de-bayern`
    into `main`.

## Verification and handoff

Step 2 is complete when:

1. **Private archive verification passes:** `de_bayern-catalogue-2026-12-04-v1`
   is audited (with any missing items captured into a new collection), the
   rebuilt `native.parquet` and reconciled `declarations/de_bayern/catalogue.json`
   and `declarations/station_metadata/review.json` are merged on `main` in
   `RivRetrieve/verification-evidence`, and controlled catalogue-origin
   certification (`verify.py --catalogue-inputs` against the reviewed
   `port/de-bayern` and `verification-evidence` commits) passes cleanly.
2. **Public checks pass on `port/de-bayern`:** `uv run pytest --logic-only`
   (including catalogue descriptor/`mlcroissant`, lazy pushdown, station
   metadata, packaging, service-policy, reference-table, and `de_bayern` unit
   tests), `uv run ruff check`, `uv run ruff format --check`, and
   `uv run ty check src` pass on `port/de-bayern`, and offline discovery
   (`rr.find`, `rr.metadata`, `rr.describe`, `rr.provenance`) works for
   `de_bayern`.
3. **Research record, tracker, and public summary are updated:** Append
   verified Step 2 findings (exhaustive WT `/download` results, CRS check
   result, slug/name divergences, *Stammdaten* metadata partition and edge
   cases, availability breakdown, and any `#876` diffs) to
   `research/de-bayern-source-access.md` (with zero em-dashes), update tracker
   [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) (fetching the
   latest body first) so `de_bayern` references `port/de-bayern` and `#1220`,
   and post a safe public summary on
   [#1220](https://github.com/RivRetrieve/RivRetrieve/issues/1220) (keeping
   private material out of public issues and this repository).

Stop at the Step 2 handoff; do not begin Steps 3–7.
