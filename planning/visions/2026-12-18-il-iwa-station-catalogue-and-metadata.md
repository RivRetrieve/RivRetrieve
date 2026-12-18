# Israel Water Authority (`il_iwa`): station catalogue and metadata

Establish Step 2 of the `il_iwa` provider port: archived Step 2 catalogue
captures and derived `native.parquet`, a reproducible network-free catalogue
builder, approved packaged format-v3 catalogue artifacts, descriptive station
metadata, and `CatalogueOnly` registration supporting offline discovery of the
Step 1 scope.

Verified completion of the Step 2 work below completes
[#1310](https://github.com/RivRetrieve/RivRetrieve/issues/1310), Step 2 of
[Program #382](https://github.com/RivRetrieve/RivRetrieve/issues/382) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed [Step 1 vision](2026-12-17-il-iwa-source-scope-and-access.md)
([#1309](https://github.com/RivRetrieve/RivRetrieve/issues/1309)).

In `RivRetrieve/RivRetrieve`, target `port/il-iwa` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's own `main` branch and archive-intake conventions.
Treat earlier exploratory notes in `#382` (September 2026) strictly as leads to
verify against retained originals.

## Inputs, captures, and offline reproducibility

Build the canonical catalogue strictly offline from verified retained originals
only, with zero live HTTP calls during `generate_catalogue.py` execution:

1. **Reuse verified Step 1 evidence (`il_iwa-access-2026-12-17-v1`):**
   - Release `487233133` in `RivRetrieve/verification-evidence` (registered on
     `main` in `RivRetrieve/verification-evidence#228`, commit `61b9b47`)
     already retains `package_show` for all four in-scope packages
     (`hydro_station`, `level_discharge`, `hidrograph`,
     `maxdischarge_yearlyvolume`), the complete `7,564`-row
     `maxdischarge_yearlyvolume` capture
     (`il-iwa-ds-maxdischarge-yearlyvolume-all`), and Thiago Nascimento's
     verbatim Hebrew `data.gov.il` terms capture
     (`il-iwa-terms-he-human-capture`, `01/01/2018`, updated `30/08/2025`).
2. **Capture and archive Step 2 catalogue inputs:**
   - Capture at conservative serial pacing (`DEFAULT_SERVICE_POLICY`,
     `>= 1.0 s`, `User-Agent: RivRetrieve`) through `https://data.gov.il/api/3/action/datastore_search`
     and archive into a new private Step 2 collection (e.g.,
     `il_iwa-catalogue-2026-12-18-v1`) with paired `.body` and `.receipt.json`
     members:
     - the complete `hydro_station` resource
       (`a0522b41-00ad-4367-a00a-2d97b050ec1d`, all `459` rows in one request);
     - exhaustive station-product membership across all `8` `level_discharge`
       resources and all `4` `hidrograph` resources via paged
       `datastore_search` with minimal `fields=...` (e.g., starting at
       `limit=100000` and adjusting if the portal caps or times out) covering
       the station-ID and observation-value columns so non-null observation
       presence can be established per quantity (note: `datastore_search_sql`
       returned HTML `HTTP 404` on `SELECT ... FROM "<resource_id>"` queries
       in pre-capture probing on `2026-12-18`; `datastore_search` paging is the
       reliable route). Any maintained capture/catalogue CLI placed under
       `src/rivretrieve/_internal/providers/il_iwa/` must respect `TID251`
       (using `build_publisher_transport(resolve_service_policy(...))` and
       `close_transport`, never direct `requests`/`urllib` imports).
   - Check whether the `1960 עד 1980` `level_discharge` resource's alternate
     column spelling (`ספיקה יומית ממוצעת (מטר קוב/שניה)` vs.
     `ספיקה יומית ממוצעת (מ''ק/שניה)`) occurs on any other resource while
     capturing membership.
3. **Build and archive `native.parquet` and private declarations:**
   - Generate `native.parquet` deterministically offline from the verified
     Step 1 and Step 2 collections and publish it as a private native
     collection (e.g., `il_iwa-catalogue-native-2026-12-18-v1`).
   - Add `declarations/il_iwa/catalogue.json`, add `il_iwa`'s reviewed
     station-metadata entry to `declarations/station_metadata/review.json`, and
     add the private archive bindings and tests required for controlled
     `verify.py --catalogue-inputs` certification in
     `RivRetrieve/verification-evidence`.

## Station universe, identity, and coordinates

- **Station universe:** Retain the **full official `hydro_station` registry**
  in `stations.parquet` (`459` rows probed `2026-12-18`; confirm exact count
  against the retained Step 2 capture) without RivRetrieve-side curation,
  preserving inactive/historical stations and stations lacking coordinates
  honestly.
- **`station_id`:** Store numeric `זיהוי תחנה` as a string without leading
  zeros (e.g., `"2105"` for *כזיב - גשר הזיו*). Verify `459` unique station
  IDs in `hydro_station` and confirm whether any station ID appearing in
  `level_discharge` or `hidrograph` is absent from `hydro_station`
  (`maxdischarge_yearlyvolume` already had `0` orphan IDs).
- **Coordinates and CRS (`PyprojCrsConversion`):**
  - `hydro_station` publishes projected grid coordinates `נ.צ. X (רוחב)` and
    `נ.צ. Y (רוחב)` on `458` of `459` rows (`17141` *NATUF - NEAR ROAD BRIDGE*
    has `null` coordinates), without explicitly naming a CRS in its CKAN
    schema.
  - Pre-capture reprojection (`2026-12-18`) of all `458` pairs via `pyproj`
    `EPSG:2039` (Israeli Transverse Mercator / New Israel Grid, Israel's
    statutory national grid) -> `EPSG:4326` placed all `458/458` stations
    cleanly inside `[34.4008..35.7910 °E, 29.5262..33.2831 °N]` with `0`
    outliers (`pyproj>=3.8.0` is already a runtime dependency on `main`).
  - Use RivRetrieve's shared `PyprojCrsConversion` (`EPSG:2039` -> `EPSG:4326`,
    `require_complete_pair=True`, `strict_numeric=True`) together with
    `ConstantCrsConversion(..., crs="EPSG:4326", on_missing="unknown",
    require_complete_pair=True, strict_numeric=True)` (following `si_arso`'s
    conversion/missing-coordinate pattern): publish **`crs = "EPSG:4326"`** for
    the `458` reprojected stations and **`crs = "unknown"`** with
    `latitude = null, longitude = null` for `17141`.
  - Check official Israel Water Authority / `gov.il` documentation during Step
    2 for any explicit ITM statement (retaining any cited publisher page
    through archive intake if relied upon), and document the numerical
    `EPSG:2039` national-grid verification honestly in `origins.py` and
    `research/il-iwa-source-access.md` (following `fi_syke`'s provenance
    documentation precedent for an unstated national grid).

## Products, availability, and published record dates

- **Five Step 1 products (`products.parquet`) and minimal Step 2
  `source_describer`:**
  1. Daily discharge from `level_discharge`: `observed_property = "discharge"`,
     canonical `unit = "m3/s"`.
  2. Event hydrograph discharge from `hidrograph`:
     `observed_property = "discharge"`, canonical `unit = "m3/s"`.
  3. Event hydrograph stage from `hidrograph`: `observed_property = "stage"`,
     canonical `unit = "m"`.
  4. Water-year annual peak discharge from `maxdischarge_yearlyvolume`:
     `observed_property = "discharge"`, canonical `unit = "m3/s"`.
  5. Water-year annual peak concurrent stage from `maxdischarge_yearlyvolume`:
     `observed_property = "stage"`, canonical `unit = "m"`.
  - Leave Step 3 physical facts (`frequency`, `statistic`, `period_type`,
    `period_anchor`) as `"unknown"` in `products.parquet` until Step 3
    ([#1311](https://github.com/RivRetrieve/RivRetrieve/issues/1311))
    establishes and certifies them.
  - Supply a minimal catalogue-level `source_describer` for
    `build_catalogue_metadata` using `generic_source_descriptions(artifact, None)`
    (`src/rivretrieve/_internal/catalogues/source_descriptions.py`), which sets
    established `quantity=KNOWN` while intentionally leaving `source_unit` and
    Step 3 `PhysicalFacts` fields `NOT_ESTABLISHED` (even though
    `products.parquet` carries canonical output units `"m3/s"` and `"m"`), so
    `source_series.parquet`, `physical_facts.parquet`, and
    `series_claims.parquet` publish cleanly without pre-empting Step 3.
- **Availability (`station_products.parquet`, `459 × 5 = 2,295` rows):**
  - **`available`:** The station has at least one verified **non-null**
    observation value for that quantity across that package's retained
    resources (`maxdischarge_yearlyvolume` already verified `247` stations with
    non-null peak discharge and `220` with non-null concurrent stage).
  - **`unknown`:** The station is absent from that package's retained resources
    or has only null values for that quantity, with an explicit
    `availability_reason`.
  - **`unavailable`:** Not used, since absence in a portal snapshot is not a
    binding publisher non-existence guarantee.
- **Published record dates and deterministic catalogue dates:**
  - Leave `published_record_start_date` and `published_record_end_date` `null`
    uniformly across all 5 products in Step 2 (`hydro_station` does not publish
    per-product observation date spans).
  - Derive `last_catalogue_check` and `catalogue_version` deterministically
    from the retained capture date(s) recorded in `native.parquet`; no build
    clock enters the descriptor
    ([docs/catalogue-provenance.md](../../docs/catalogue-provenance.md)).

## Descriptive station metadata (`station_metadata.parquet`)

Publish descriptive station metadata through RivRetrieve's shared path
([docs/station-metadata.md](../../docs/station-metadata.md)):

- **`station_name`:** Map **only `שם עברית`** (`459/459` populated, `0`
  blanks probed `2026-12-18`). Mapping both Hebrew and English (`שם אנגלית`,
  `397/459` populated) would make the scalar summary `station_name` column
  `null` on all `397` bilingual gauges under `docs/station-metadata.md`. Keep
  `שם אנגלית` preserved verbatim in `native.parquet`.
- **`water_body_name`:** Expose **`תחום התנקזות של נחל ראשי`** (`449/459`
  non-blank across `64` main drainage basins). Because the native Hebrew field
  name explicitly denotes *"drainage basin of main stream"*, exposing it under
  its native field name follows `it_arpae` (`subbasin_name`) and `fi_syke`
  (`PaaVesalNimi`) without misrepresenting parent basins as tributary stream
  reaches.
- **`drainage_area`:** Expose **`שטח היקוות (קמ''ר)`** (unit `km²` / `km2`,
  `356/459` non-null), preserving all published numeric values **verbatim**
  without inventing an undocumented sentinel mask — including `99999` on
  karst-spring headwater gauges `30110` (*BANYAS-THE NATURE RESERVE*) and
  `30131` (*DAN - THE NATURE RESERVE*) and `0` on `23103` (*HARO'A - HAR
  HANEGEV 6*), matching `si_arso`'s verbatim preservation of `99999.99` /
  `88888.88`. Disclose the two `99999` karst-headwater values, `0`, and the
  `15` `שטח משותף = 'כן'` (shared-catchment) flags explicitly in
  `STATION_METADATA_NOTICE` and `declarations/station_metadata/review.json`.
- **`elevation`:** None (`hydro_station` publishes no elevation field).
- **Retained native-only attributes:** Preserve `שם אנגלית`, `תאריך הקמה`,
  `שטח משותף`, `מספר קבוצה`, `סטטוס תחנה נוכחי`, and raw ITM `נ.צ. X (רוחב)` /
  `נ.צ. Y (רוחב)` in `native.parquet` without forcing them into unrelated
  `station_metadata` roles.

## Provider registration, format-v3 artifacts, and terms

- **Registration and mandatory `--logic-only` enrollments on `port/il-iwa`:**
  - Register `il_iwa` as `CatalogueOnly` in
    `src/rivretrieve/_internal/providers/il_iwa/declaration.py`, including a
    minimal `catalogue_capture` `PublisherServicePolicy` for
    `https://data.gov.il` (`DEFAULT_SERVICE_POLICY`) as required by
    `tests/test_provider_service_policies.py`.
  - Enroll `il_iwa` in `BUILTIN_PROVIDER_IDS`
    (`src/rivretrieve/_internal/provider_manifest.py`),
    `ORIGIN_GATE_ENROLLED_PROVIDERS`
    (`src/rivretrieve/_internal/catalogue_origins.py`), and
    `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`
    (`src/rivretrieve/_internal/catalogues/artifact.py`).
  - Regenerate `docs/_generated/reference-tables.md` and
    `docs/request-policies.md` via `scripts/generate_reference.py`, regenerate
    the provider metadata table in `docs/station-metadata.md` via
    `docs/scripts/metadata_fields.py`, add a minimal `docs/providers/il_iwa.md`
    placeholder satisfying `tests/test_documentation.py` (including the
    `| Request policy |` summary row referencing `` `rr.policy("il_iwa")` ``
    and `](../request-policies.md#policies-by-provider)`), and update any
    shared contract tests (including `tests/test_documentation.py` policy-row
    counts, `tests/test_provider_service_policies.py`, discovery, catalogue,
    metadata, and packaging checks) needed for `uv run pytest --logic-only` to
    pass. Leave the complete user guide for Step 7
    ([#1315](https://github.com/RivRetrieve/RivRetrieve/issues/1315)).
- **Packaged format-v3 artifacts:** Commit the complete generated catalogue
  under `src/rivretrieve/_internal/providers/il_iwa/catalogue/`:
  `format.json` (with `provenance_sha256`), `provider.json`,
  `products.parquet`, `stations.parquet`, `station_products.parquet`,
  `source_series.parquet`, `physical_facts.parquet`, `series_claims.parquet`,
  `station_metadata.parquet`, `provenance.json`, all five
  `provenance_*.parquet` relation tables, and `croissant.json`.
- **Provider metadata, terms, and verbatim provenance parity:**
  - Populate `ProviderInfoCatalog` fields for `CatalogueOnly`
    (`live_stations=False`, `live_products=False`,
    `live_station_products=False`, `bulk_observations="none"`, deterministic
    `catalogue_version`).
  - Follow `build_catalogue_metadata` and `verified_source_terms`
    (`src/rivretrieve/_internal/acquisition_provenance.py`) strictly:
    `provider.json["license"]` and `provider.json["citation"]` must equal
    `verified_catalogue_terms(evidence)` **verbatim** (or `null`), never a
    RivRetrieve-authored summary, and one issuer cannot carry two distinct
    `kind="license"` statements. Because `hydro_station` declares `cc-by`
    (`il-iwa-pkg-hydro-station.body`) while the three observation packages
    declare `other-open` governed by the `Data.Gov.il` Open Data License
    (`il-iwa-terms-he-human-capture.body`, updated `30/08/2025`), record
    non-uniform/custom licence clauses as `kind="terms"` `SourceStatement`
    records (leaving `provider.json["license"] = null` rather than merging two
    licences by guess) and record the verbatim Hebrew attribution requirement
    (`בשימוש במידע, עליך לציין את מקור המידע.`) as `kind="citation"` (or
    `kind="terms"` with `provider.json["citation"] = null` if no single
    verbatim citation string applies). Read raw bytes from retained `.body`
    files rather than Markdown-normalized excerpts when populating
    `SourceStatement.exact_text`.

## Open to engineering discretion and boundaries left to later Efforts

- **Left to the Step 2 implementing agent:** Exact `product_id` strings,
  `availability_reason` wording, exact `native.parquet` column naming
  (preserving raw source values), and `datastore_search` paging tuning during
  Step 2 capture.
- **Explicitly out of Step 2 scope:**
  - **Step 3 ([#1311](https://github.com/RivRetrieve/RivRetrieve/issues/1311)):**
    Certified `SourceIdentity`, `PhysicalFacts` (`frequency`, `statistic`,
    `temporal_support`, time zone, day definition, `רום המים` vertical datum),
    `0`-vs-`null` semantics, `hidrograph` `AnnotationSchema`
    (`סוג נתון`/`סוג זרימה`/`סוג רשומה`), and `maxdischarge_yearlyvolume`
    placeholder times / two-digit year labels / notes.
  - **Step 4 ([#1312](https://github.com/RivRetrieve/RivRetrieve/issues/1312)):**
    Dynamic `package_show` hydrological-year resource resolution,
    `datastore_search` station filtering and pagination, window boundaries
    crossing resources, transient `HTTP 409` retry behavior, and
    empty-vs-failure semantics.
  - **Step 5 ([#1313](https://github.com/RivRetrieve/RivRetrieve/issues/1313)):**
    Upgrading `declaration.py` from `CatalogueOnly` to `LiveStages` and wiring
    runtime fetch/parse stages.
  - **Steps 6–8 ([#1314](https://github.com/RivRetrieve/RivRetrieve/issues/1314)–[#1316](https://github.com/RivRetrieve/RivRetrieve/issues/1316)):**
    Full retrieval verification (including Caravan-Israel Zenodo comparison and
    historical reach), complete `docs/providers/il_iwa.md`, and Step 8 manual
    review by Thiago Nascimento before merging `port/il-iwa` into `main` and
    ticking `#870`.

## Verification and handoff

Step 2 is complete when:

1. **Private archive verification passes:** The Step 2 catalogue capture
   collection and rebuilt `native.parquet` collection are published in
   `RivRetrieve/verification-evidence` (verified byte-identical via independent
   `archive fetch`), `declarations/il_iwa/catalogue.json`,
   `declarations/station_metadata/review.json`, and private archive
   bindings/tests are merged on `main` in `RivRetrieve/verification-evidence`,
   and controlled catalogue-origin certification (`verify.py
   --catalogue-inputs` against the reviewed `port/il-iwa` and
   `verification-evidence` commits) passes cleanly.
2. **Public checks pass on `port/il-iwa`:** `uv run pytest --logic-only`
   (including catalogue descriptor/`mlcroissant`, lazy pushdown, station
   metadata, packaging, service-policy, reference-table, and `il_iwa` unit
   tests), `uv run ruff check`, `uv run ruff format --check`, and
   `uv run ty check src` pass on `port/il-iwa`, and offline discovery
   (`rr.find`, `rr.metadata`, `rr.describe`, `rr.provenance`) works cleanly for
   `il_iwa`.
3. **Research record, tracker, and public summary are updated:** Append
   verified Step 2 findings (exact `hydro_station` and 13-resource membership
   counts, orphan-ID check, CRS/ITM check, metadata field edge cases including
   `99999`/`0`/`שטח משותף`, and any `#382` diffs) to
   `research/il-iwa-source-access.md`, update tracker
   [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) (fetching the
   latest body first) so `il_iwa`'s line reflects Step 2 completion and
   readiness for Step 3 `#1311`, and post a concise, safe public handoff
   summary on [#1310](https://github.com/RivRetrieve/RivRetrieve/issues/1310)
   (keeping private material out of public issues and this repository).

Stop at the Step 2 handoff; do not begin Steps 3–7.
