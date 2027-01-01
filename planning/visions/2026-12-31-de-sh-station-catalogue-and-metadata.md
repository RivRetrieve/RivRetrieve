# Germany (Schleswig-Holstein): LfU SH Pegel open data (`de_sh`) — station catalogue and metadata

Establish Step 2 of the `de_sh` provider port: an archived deterministic
`native.parquet` and reviewed declarations (`declarations/de_sh/catalogue.json`,
`declarations/de_sh/station_metadata.json`, and archive bindings) in
`RivRetrieve/verification-evidence`, a reproducible network-free v4
`CatalogueBuildPlugin` (`catalogue_build.py`, `generate_catalogue.py`, and
`origins.py`) plus temporary `CatalogueOnly` registration (`plugin.py`) on
`port/de-sh`, approved packaged **Format v4** catalogue artifacts and
descriptive station metadata (`station_metadata.parquet` +
`metadata_fields.json`), updated `docs/station-metadata.md`, and end-to-end
certification through both public and private verification suites.

Verified completion of the Step 2 work below completes
[#1770](https://github.com/RivRetrieve/RivRetrieve/issues/1770), Step 2 of
[Program #1301](https://github.com/RivRetrieve/RivRetrieve/issues/1301)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[Use a dedicated port branch](../../docs/maintenance/provider-ports.md#use-a-dedicated-port-branch),
[Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed [Step 1 vision](2026-12-31-de-sh-source-scope-and-access.md)
([#1774](https://github.com/RivRetrieve/RivRetrieve/issues/1774)).

In `RivRetrieve/RivRetrieve`, target `port/de-sh` as the base branch for all
PRs in Steps 1–7 (**never `main`**) and keep all changes strictly outside
shared-engine code (`src/rivretrieve/_internal/providers/de_sh/`, `tests/`, and
regenerated `docs/station-metadata.md`). In `RivRetrieve/verification-evidence`,
follow that repository's `main` branch and archive-intake conventions.

## Inputs, captures, and offline reproducibility

Build the canonical catalogue strictly offline from verified retained open-data
originals, with zero live HTTP calls during `generate_catalogue.py` execution
and zero use of Impressum-bound `hsi-sh.de/pegel/stamm_csv/*` files:

1. **Reuse verified Step 1 originals (`de_sh-access-2026-12-31-v1`):**
   - Release `505198415` in `RivRetrieve/verification-evidence` (registered on
     `main` in `RivRetrieve/verification-evidence#340`, commit `f1f4024`)
     already retains every openly licensed source needed for Step 2:
     - `web/de-sh-ckan-lfu-pegel-all.body` (`8,047,903 B`, `CC BY 4.0`,
       `841` station-product packages covering `620` unique stations with
       `620/620` WGS84 `extras.spatial` coordinates, water-body and
       operational-status tags, LKN `contact_name`, `licenseAttributionByText:
       "LfU-SH"`, and embedded `extras.original_rdf` DCAT-AP.de statements);
     - `web/de-sh-llur-pegel-csv.body` (`107,820 B`, `dl-by-de/2.0`, `809` rows
       / `566` stations, frozen `2020-01-22`) and
       `web/de-sh-llur-pegel-stammdaten-json.body` (`2,896 B`, proving
       `einzugsgebiet` in `km²` and documenting `pnp` without unit or vertical
       datum);
     - `web/de-sh-ckan-pkg-pegel-stammdaten.body` (`dl-by-de/2.0`,
       `licenseAttributionByText: "LLUR-SH"`),
       `web/de-sh-ckan-pkg-hydro-messnetz.body` (`CC BY 4.0`),
       `web/de-sh-schema-abfluss.body`, `web/de-sh-schema-wasserstand.body`,
       and `web/de-sh-hsi-impressum.body`.
   - Step 2 does **not** crawl individual observation CSVs. Optionally run one
     dated bounded check on `WFS_UWAT` (`GetCapabilities`); whether it remains
     unreachable or succeeds, log the observation in
     `research/de-sh-source-access.md` for future reference without expanding
     Step 2's CKAN + `llur` scope.
   - Any maintained offline capture/refresh helper added under
     `src/rivretrieve/_internal/providers/de_sh/` must obtain transport via
     `build_publisher_transport(resolve_service_policy(...))` (`TID251`-clean)
     and honor `Crawl-delay: 10` on `opendata.schleswig-holstein.de`.
2. **Build and archive `native.parquet` and private declarations:**
   - Implement `--native-only` in `generate_catalogue.py` / `catalogue_build.py`
     to materialize `native.parquet` deterministically offline from the verified
     `de_sh-access-2026-12-31-v1` recordings (`de-sh-ckan-lfu-pegel-all.body`
     and `de-sh-llur-pegel-csv.body`). Apply the metadata-only `106`-station
     exclusion during `--native-only` so `native.parquet` holds the exact
     **`514` post-filter stations** (needing no `project_native_for_origins`
     hook, matching `de_niwis`'s surface-water native table pattern), retaining:
     - the raw CKAN and matched `llur` columns needed for coordinates, lineage,
       and `StationMetadataField` projection;
     - an explicit `has_llur_stammdaten` (`Boolean`) match indicator so
       `merge_scoped_station_metadata` accurately assigns `llur_stammdaten`
       scope membership even if a matched station's exposed `llur` columns are
       all null;
     - per-station product presence booleans (`has_abfluss`, `has_wasserstand`)
       and raw CKAN CSV download URLs (`abfluss_csv_url`, `wasserstand_csv_url`)
       verified against the deterministic template during `--native-only`.
   - Publish `native.parquet` as a private manifest-bound collection (e.g.,
     `de_sh-catalogue-native-2026-12-31-v1`, validated via `archive validate`
     and independent `archive fetch` SHA-256 parity; remove local staging dirs
     immediately after verification).
   - Author in `RivRetrieve/verification-evidence`:
     - `declarations/de_sh/catalogue.json` (selection document binding
       `de_sh-access-2026-12-31-v1` recordings and
       `de_sh-catalogue-native-2026-12-31-v1` `native.parquet`);
     - `declarations/de_sh/station_metadata.json` (following the closed schema
       enforced by `tests/source/test_station_metadata_sources.py`, recording
       every exposed field and every withheld raw field with reasons);
     - `de_sh` archive bindings in `archive/test_bindings.py` and source
       catalogue checks as needed for `verify.py --catalogue-inputs`.
   - Extend the single continuing private research record
     `research/de-sh-source-access.md` with Step 2 catalogue findings (exact
     `620 → 514` metadata-only exclusion counts, supersession of Step 1's
     provisional lake/estuarine notes, CKAN vs. `llur` name/water-body/coordinate
     reconciliation, `pnp` caveat, and verification results).

## Station universe, metadata-only filtering, and Step 1 refinement

- **Metadata-only filtering principle (supersedes Step 1 provisional notes):**
  Station membership in Step 2 is determined **exclusively from explicit
  publisher metadata** — never by inspecting observation CSV values (`valueType`)
  and never by heuristic name regexes (which misclassify municipalities such as
  `114591` *Tiebensee*, pumping stations, and river-through-lakes). This
  explicitly supersedes Step 1's provisional exploratory exclusions of `~8`
  estuarine `thw`/`tlw`-only gauges and `~112` stage-only inland lakes; record
  this supersession in `research/de-sh-source-access.md` and as a brief comment
  on `#1301`. Runtime handling of `valueType` (`mw`, `ew`, `thw`, `tlw`) is
  deferred cleanly to Step 3 (`#1775`).
- **Exact exclusion rule (`106` stations excluded during `--native-only`,
  `0` Q):**
  After removing the five boilerplate CKAN tags (`"Pegel"`, `"Abfluss"`,
  `"Wasserstand"`, `"in Betrieb"`, `"stillgelegt"`), assert that at most one
  remaining water-body tag exists per station (failing fast if CKAN adds
  multi-tag anomalies). Derive each station's explicit publisher water body as
  that CKAN water-body tag, falling back to `llur` `pegel.csv` `gewaesser` only
  when CKAN has no water-body tag and `gewaesser` is non-empty and not `"---"`
  (this fallback triggers on a single station: `111091` *Hooge Schulwarft* →
  `"Nordsee"`). Exclude a station if and only if that explicit publisher water
  body is `"Nordsee"` (`103` stations: `102` in CKAN + `111091` via `llur`) or
  `"Salzwasserbiotop Beltringharde"` (`3` stations).
- **Retained station universe (`514` stations, `735` station-product pairs):**
  - `221` stations with both `Abfluss` and `Wasserstand`, plus `293`
    `Wasserstand`-only stations (`0` `Abfluss`-only);
  - `305` active (`in Betrieb`) and `209` retired (`stillgelegt`) stations;
  - `465/514` stations matched in `llur` `pegel.csv` (`49/514` absent from the
    2020 `llur` snapshot).
  - Includes inland rivers, canals, `Binnenpegel` drainage, estuarine river
    gauges, inland lakes, and coastal lagoons without a `"Nordsee"` tag, with
    verbatim `station_name` and `water_body_name` preserved for user filtering.
- **`station_id`:** 6-digit LfU SH `mstnr` string extracted from CKAN
  `extras.uri` (`http://lfu.landsh.de/pegel/{mstnr}/{Abfluss|Wasserstand}`),
  verified unique with zero blanks and identical across paired `Abfluss` and
  `Wasserstand` packages.

## Coordinates and CRS

- **Source:** Live CKAN `extras.spatial` GeoJSON `Point` coordinates
  (`[longitude, latitude]`, `514/514` retained stations non-null, `0`
  discrepancies between paired Q and W packages).
- **CRS declaration:** Declare `crs = "EPSG:4326"` as documented in the
  retained CKAN DCAT-AP.de recording (`de-sh-ckan-lfu-pegel-all.body`), where
  `extras.spatial` is RFC 7946 GeoJSON (WGS84 `EPSG:4326`) and
  `extras.original_rdf` encodes `"POINT(lon lat)"^^geo:wktLiteral` (OGC
  GeoSPARQL default `CRS84` / `EPSG:4326`). Validate all `514` coordinates
  against Schleswig-Holstein's geographic bounding box.

## Format v4 station metadata (`StationMetadataField`)

Publish directly in **Format v4** (`CATALOGUE_FORMAT_VERSION = 4`) via
`CatalogueBuildPlugin` (`catalogue_build.py`, `origins.py`,
`generate_catalogue.py`). Because `llur_stammdaten` is a partial secondary
source (`465/514` stations) while `ckan_lfu` covers all `514/514` stations,
build `station_metadata.parquet` and `metadata_fields.json` using
`merge_scoped_station_metadata` (with `include_source_scopes=True` and
`allow_source_scopes=True`) over two scoped native partitions projected from
`native.parquet` (`ckan_lfu` for all `514` rows, `llur_stammdaten` filtered by
`has_llur_stammdaten == True` for the `465` matched rows), emitting
`source_scopes: List(String)` with distinct native column names so no
scope-prefix collision occurs:

- **Shared core mappings (3 core roles; `elevation_m` / `elevation_datum`
  omitted):**
  1. `station_name` (`String`, `core_column="station_name"`,
     `source_scope="ckan_lfu"`, `514/514`): parsed from CKAN `title` by
     stripping `"Wasserstand Pegel "` / `"Abfluss Pegel "` and stripping only
     an exact matched trailing `" - <water_body>"` suffix (preserving
     hyphenated station names such as `114396` *Westerrade - Struckau*).
  2. `water_body_name` (`String`, `core_column="water_body_name"`,
     `source_scope="ckan_lfu"`, nullable): verbatim CKAN water-body tag
     (`null` when untagged).
  3. `einzugsgebiet` (`Float64`, `core_column="drainage_area_km2"`,
     `source_unit="km²"`, `source_scope="llur_stammdaten"`, `384/514` non-null;
     unit supported by retained `de-sh-llur-pegel-stammdaten-json.body`
     `"Größe des Einzugsgebiets in km²"`; `0` zeros, `0` negatives).
- **Curated extra columns (`core_column=None`):**
  - From `ckan_lfu` (`514/514`):
    - `betriebsstatus` (`String`): operational status tag (`"in Betrieb"` or
      `"stillgelegt"`).
    - `contact_name` (`String`): operating LKN.SH regional office from CKAN
      `extras.contact_name` (e.g. `"LKN, Kiel"`, `"LKN, Husum"`, `"LKN,
      Itzehoe"`, `"LKN, Flintbek"`).
  - From `llur_stammdaten` (`465/514` matched):
    - `gewaesserfolge` (`String`, `91` non-null): hydrographic river-chain
      hierarchy (German: *Gewässerfolge*).
    - `stillgelegtAm` (`Date`, `161` non-null): decommissioning date in ISO
      8601.
    - `pnp` (`Float64`, `463` non-null, **`core_column=None`**): gauge-zero
      height (*Pegelnullpunkt*) kept verbatim as an extra column rather than
      core `elevation_m` because `pegel-stammdaten.json` publishes neither unit
      nor vertical datum (`NHN` vs. `NN`) and contains `0.0` values.
    - `pnp_gueltig_ab` (`Date`): validity start date of the recorded `pnp`.
- **Withheld raw fields (recorded with reasons in
  `declarations/de_sh/station_metadata.json`):**
  - `llur` `geogrLaenge` / `geogrBreite` (frozen 2020 snapshot redundant with
    live `620/620` CKAN coordinates; 19 stations differ by ~600 m);
  - `llur` `betreiber` (redundant with `100%`-coverage CKAN `contact_name`,
    matching `546/547`);
  - `llur` `pegelName` / `gewaesser` (redundant with live CKAN `station_name`
    and `water_body_name`);
  - `llur` `von` / `bis` / `isDFUE` (frozen 2020 snapshot dates and
    per-parameter telemetry flag);
  - CKAN `temporal_start` / `temporal_end` (dataset listing dates must not be
    turned into coverage promises);
  - internal lineage columns (`has_llur_stammdaten`, `has_abfluss`,
    `has_wasserstand`, `abfluss_csv_url`, `wasserstand_csv_url`).
- **Documentation & provider-level notice:** Follow `provider-ports.md`'s
  provider-column documentation policy: author concise plain-English
  `StationMetadataField.description` summaries and official `http`/`https`
  `reference_url` links wherever the agency documents a field (e.g., `llur`
  fields documented in `pegel-stammdaten.json` / CKAN `pegel-stammdaten`), and
  leave `description` / `reference_url` unset (`None`) where the agency
  publishes no field documentation rather than guessing from the field name.
  Populate `CatalogueBuildPlugin.station_metadata_notice` (which surfaces in
  the packaged `croissant.json` `station_metadata` description) and
  `declarations/de_sh/station_metadata.json` with the provider-level caveats:
  dual open-data sources (`CC BY 4.0` + `dl-by-de/2.0`), partial `llur`
  supplement coverage (`465/514`), unstated unit/vertical datum and `0.0`
  values on `pnp`, and the presence of inland lakes, coastal lagoons, and
  estuarine river gauges in LfU SH's `Pegel` catalogue.

## Products, availability, provenance, and temporary plugin registration

- **Provisional Step 2 products (`products.parquet`):**
  1. `abfluss`: `observed_property = "discharge"`, canonical `unit = "m3/s"`,
     `native_id = "abfluss"`.
  2. `wasserstand`: `observed_property = "stage"`, canonical `unit = "m"`,
     `native_id = "wasserstand"`.
  - Leave Step 3 physical facts (`frequency`, `statistic`, `period_type`,
    `period_anchor`) as `"unknown"` in `products.parquet` and use
    `generic_source_descriptions` (keeping `source_unit` and Step 3
    `PhysicalFacts` `NOT_ESTABLISHED`) until Step 3 (`#1775`) establishes them.
- **Station-product associations (`station_products.parquet`, `735` rows) &
  CSV download URLs:**
  - Map every retained `(station_id, product_id)` listed in CKAN (`221`
    `abfluss` + `514` `wasserstand`) with **`availability = "unknown"`** (do
    not infer `"available"` from a CKAN package listing without inspecting
    observation CSVs).
  - Verify during `--native-only` (and build) that every retained CKAN CSV
    resource URL matches the deterministic template
    `https://hsi-sh.de/pegel/download/{mstnr}_{q|w}_messwerte.csv` (already
    verified `841/841` with `0` mismatches against `de-sh-ckan-lfu-pegel-all.body`),
    retaining raw URLs in `native.parquet` for lineage and emitting **no extra
    packaged lookup JSON file** (failing fast if any future URL deviates).
- **Dual-licence `provider.json` provenance:**
  Follow [docs/catalogue-provenance.md](../../docs/catalogue-provenance.md#provider-maintenance):
  because `de_sh` combines two distinct issuing bodies and open licences
  (LfU SH `CC BY 4.0` and predecessor LLUR `dl-by-de/2.0`), leave scalar
  `license = None` and `citation = None` on `provider.json` (no combined
  scalar), and bind verbatim original-language German `kind = "terms"`
  statements (`verified_public_recording` `exact_text` parity verified against
  raw retained bytes) for **both** LfU SH (`CC BY 4.0`, `LfU-SH`, raw-data
  disclaimer in `de-sh-ckan-lfu-pegel-all.body`) and predecessor LLUR
  (`dl-by-de/2.0`, `LLUR-SH` in `de-sh-ckan-pkg-pegel-stammdaten.body`).
- **Temporary `CatalogueOnly` registration (`plugin.py`):**
  Add lazy `PLUGIN = ProviderPlugin(provider_id=PROVIDER_ID, countries=("DE",),
  catalogue=..., observations=CatalogueOnly(), required_credentials=(),
  optional_credentials=())` in `src/rivretrieve/_internal/providers/de_sh/plugin.py`
  with zero eager imports of `catalogue_build`, `generate_catalogue`, or
  `origins`, so built-in discovery enrolls `de_sh` immediately into origin
  certification without activating observation retrieval yet (promoted to
  `LiveStages` in Step 5 `#1769`).
- **Regenerate `docs/station-metadata.md`:** Run
  `uv run python docs/scripts/metadata_fields.py` on `port/de-sh` and confirm
  `uv run python docs/scripts/metadata_fields.py --check` passes.

## Verification and handoff

Step 2 requires coordinated PRs in `RivRetrieve/verification-evidence` (`main`)
and `RivRetrieve/RivRetrieve` (`port/de-sh`, **never `main`**):

1. **Private archive deliverables (`RivRetrieve/verification-evidence`, `main`):**
   - Publish `de_sh-catalogue-native-2026-12-31-v1` (verified via `archive
     validate` and independent `archive fetch` SHA-256 parity; delete temporary
     staging directories immediately after verification).
   - Register it in `inventory/collections.json`, add
     `declarations/de_sh/catalogue.json`,
     `declarations/de_sh/station_metadata.json`, `archive/test_bindings.py`
     entries, and extend `research/de-sh-source-access.md`.
   - Pass `archive validate` and `pytest -q` in `verification-evidence`.
2. **Public catalogue & plugin deliverables (`RivRetrieve/RivRetrieve`, `port/de-sh`):**
   - Commit `src/rivretrieve/_internal/providers/de_sh/` (`__init__.py`,
     `plugin.py`, `origins.py`, `generate_catalogue.py`, `catalogue_build.py`,
     and certified Format v4 `catalogue/` artifacts — excluding `native.parquet`),
     focused synthetic unit tests (using `tests/_synthetic/` builders), and
     updated `docs/station-metadata.md`.
   - Confirm zero shared-engine file modifications on `port/de-sh`.
   - Pass in `RivRetrieve`:
     - `uv run ruff check` and `uv run ty check`,
     - `uv run pytest --logic-only` (including `tests/test_catalogue_lazy_pushdown.py`
       and `de_sh` unit tests),
     - `uv run python docs/scripts/metadata_fields.py --check`.
3. **Controlled genuine-input certification (`verify.py`):**
   - Run `verify.py --catalogue-inputs` from a clean reviewed
     `verification-evidence` checkout against the exact reviewed `port/de-sh`
     commit (keeping both checkouts spotless via external
     `UV_PROJECT_ENVIRONMENT` and `python -B` per `evidence.md`), covering
     `RivRetrieve`'s `tests/test_catalogue_origin_certification.py` (verifying
     `verified_public_recording` `exact_text` parity and Croissant validation)
     and `verification-evidence`'s dynamic
     `tests/source/test_station_metadata_sources.py` (verifying
     `declarations/de_sh/station_metadata.json` parity against
     `origins.STATION_METADATA_FIELDS`). Immediately remove the six heavy
     ephemeral `verify.py` subdirectories (`cache`, `rivretrieve-environment`,
     `archive-environment`, `home`, `evidence`, `test-inputs`) after inspecting
     logs/summaries.
4. **Public handoff:**
   - Post a brief refinement note on
     [#1301](https://github.com/RivRetrieve/RivRetrieve/issues/1301) recording
     the metadata-only filtering supersession of Step 1's provisional
     lake/estuarine exclusions.
   - Post a concise, safe public Step 2 handoff summary on
     [#1770](https://github.com/RivRetrieve/RivRetrieve/issues/1770) (keeping
     private originals out of public issues/code), mark `#1770` complete
     (closed) once both PRs are merged and verified, and keep `#870` at
     `- [ ] 🚧` (not ticked until Step 8 merges into `main`).

Step 2 is complete when the archived `native.parquet`, reviewed declarations,
and extended `research/de-sh-source-access.md` are merged on
`RivRetrieve/verification-evidence` (`main`), the certified Format v4
catalogue, `CatalogueBuildPlugin`, temporary `CatalogueOnly` plugin, tests, and
`docs/station-metadata.md` are merged on `port/de-sh` with passing controlled
`verify.py` certification, and the safe handoff summaries are posted on `#1301`
and `#1770`. Stop at the Step 2 handoff; do not begin Steps 3–7.
