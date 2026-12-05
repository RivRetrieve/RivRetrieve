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
     receipts, and verify a 100% station-universe match against Step 1's
     `fluesse-map-*` originals.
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

- **Strict CRS rule (matching `ie_epa` #1106):** Inspect GKD Bayern's map
  scripts and published documentation during Step 2 (retaining any cited
  publisher page/script through archive intake if relied upon). Publish
  `crs = "EPSG:4326"` **only** when a GKD publisher document explicitly states
  the coordinate reference system of those station coordinates — a web-map
  display projection (such as Leaflet's default) alone does not justify the
  label. Otherwise publish `crs = "unknown"` while keeping `latitude` and
  `longitude` unchanged.
- Record the CRS check result (and, as context only, any comparison with
  *Stammdaten* `ETRS89 / UTM Zone 32N` grid coordinates) in the continuing
  private research record.

## Products, availability, and published record dates

- **12 Step 1 products (`products.parquet`):** Declare the 12 products covering
  `discharge`, `stage`, and `temperature` across daily (`mean`, `max`, `min`
  from `jahreswerte/tabelle`) and sub-daily (`einzelwerte` from
  `messwerte/tabelle`). Assert only Step 1/2 facts (such as `observed_property`
  and `unit` where established); leave Step 3 physical facts (`frequency`,
  `statistic`, `period_type`, `period_anchor`) as `"unknown"` until Step 3
  ([#1221](https://github.com/RivRetrieve/RivRetrieve/issues/1221)) establishes
  and certifies them.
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
- **Published record dates:** Leave `published_record_start_date` and
  `published_record_end_date` `null` uniformly across all 12 products in
  Step 2 (avoiding asymmetric WT-only dates and avoiding >1,000 extra live
  Q/W `/download` requests).

## Descriptive station metadata (`station_metadata.parquet`)

Publish descriptive metadata through RivRetrieve's shared station-metadata path
([docs/station-metadata.md](../../docs/station-metadata.md)):

- **`station_name`:** Native station name (`n` from `LfUMap.init` / *Stammdaten*).
- **`water_body`:** `Gewässer` (`g` / *Stammdaten*).
- **`drainage_area`:** `Einzugsgebiet` (`km²`) from hydrometric
  (`wasserstand`/`abfluss`) *Stammdaten*. Map `--` to `source_null`; assign
  `no_metadata` for water-temperature-only stations where *Stammdaten* omits
  `Einzugsgebiet`.
- **`elevation`:** `Pegelnullpunktshöhe` (`m`) with its verbatim published
  datum label (e.g. `m NHN (DHHN2016)`, `m NN (DHHN12)`, `m NN (Alt_System)`)
  from hydrometric *Stammdaten*. Parse German decimal commas and thousands
  separators (including Alpine gauges `>= 1,000 m`), map `--` (such as
  `(virtuell)` gauges) to `source_null`, and **withhold `Geländehöhe`** on
  water-temperature-only stations (`no_metadata`) so gauge-zero height is never
  mixed with ground elevation.
- Prefer hydrometric (`wasserstand`, else `abfluss`) *Stammdaten* over
  `wassertemperatur` *Stammdaten* for stations appearing in both, using
  `wassertemperatur` *Stammdaten* only for water-temperature-only stations.
- Retain additional useful *Stammdaten* fields (such as `Betreiber`,
  `Ostwert`/`Nordwert`, `Flusskilometer`, `Gemeinde`, `Landkreis`, and raw
  `Pegelnullpunktshöhe` text) in `native.parquet` for Step 3/7 use.

## Provider registration, format-v3 artifacts, and terms

- **Registration on `port/de-bayern`:** Register `de_bayern` as
  `CatalogueOnly` in `src/rivretrieve/_internal/providers/de_bayern/declaration.py`,
  enroll `de_bayern` in `BUILTIN_PROVIDER_IDS`
  (`src/rivretrieve/_internal/provider_manifest.py`) and
  `ORIGIN_GATE_ENROLLED_PROVIDERS`
  (`src/rivretrieve/_internal/catalogue_origins.py`), and add any minimal
  packaging/discovery/documentation test enrollments required by existing
  contract suites (leaving the full user guide for Step 7
  [#1225](https://github.com/RivRetrieve/RivRetrieve/issues/1225)).
- **Packaged format-v3 artifacts:** Commit the complete generated catalogue
  under `src/rivretrieve/_internal/providers/de_bayern/catalogue/`:
  `format.json` (with `provenance_sha256`), `provider.json`, `products.parquet`,
  `stations.parquet`, `station_products.parquet`, `source_series.parquet`,
  `physical_facts.parquet`, `series_claims.parquet`, `station_metadata.parquet`,
  `provenance.json`, all five `provenance_*.parquet` relation tables, and
  `croissant.json`.
- **Terms and provenance parity:** `provider.json` must match
  `verified_catalogue_terms` verbatim using the German `SourceStatement.exact_text`
  recorded from Step 1's retained `/de/impressum` original:
  - `license`: `"Namensnennung 4.0 International (CC BY 4.0)"`
    (`https://creativecommons.org/licenses/by/4.0/deed.de`)
  - `citation`: `"Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de"`

## Open to engineering discretion and boundaries left to later Efforts

- **Left to the Step 2 implementing agent:** Exact `product_id` strings,
  `availability_reason` wording, exact `native.parquet` column layout,
  `last_catalogue_check` date, representation of stations whose native names
  differ across maps (e.g. `10091008` *Passau* vs. *Passau-Donau*) in
  `station_metadata`, and any minimal `docs/providers/de_bayern.md` placeholder
  or reference-table updates required by existing repository tests.
- **Explicitly out of Step 2 scope:**
  - **Step 3 ([#1221](https://github.com/RivRetrieve/RivRetrieve/issues/1221)):**
    `SourceIdentity`, `PhysicalFacts`, daily `max`/`min` `temporal_support`,
    series vertical-datum semantics, sub-daily cadence/time-zone/DST
    verification, and `de_bayern.series` annotations.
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
   metadata, packaging, and `de_bayern` unit tests), `ruff check`, and
   `ty check` pass on `port/de-bayern`, and offline discovery (`rr.find`,
   `rr.metadata`, `rr.describe`, `rr.provenance`) works for `de_bayern`.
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
