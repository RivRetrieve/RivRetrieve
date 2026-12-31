# Germany (North Rhine-Westphalia): LANUK OpenGeodata (`de_nrw`) — station catalogue and metadata

Establish Step 2 of the `de_nrw` provider port: archived Step 2 ZIP Central
Directory and station-table inputs plus deterministic `native.parquet` and
private declarations/bindings in `RivRetrieve/verification-evidence`, a
reproducible network-free v4 catalogue plugin (`catalogue_build.py`,
`generate_catalogue.py`, `origins.py`, provisional `series.py`), approved
packaged **Format v4** catalogue artifacts and descriptive station metadata
(`station_metadata.parquet` + `metadata_fields.json`), and `CatalogueOnly`
registration supporting offline discovery of the settled Step 1 scope.

Verified completion of the Step 2 work below completes
[#1777](https://github.com/RivRetrieve/RivRetrieve/issues/1777), Step 2 of
[Program #461](https://github.com/RivRetrieve/RivRetrieve/issues/461) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed [Step 1 vision](2026-12-31-de-nrw-source-scope-and-access.md)
([#1771](https://github.com/RivRetrieve/RivRetrieve/issues/1771)).

In `RivRetrieve/RivRetrieve`, target `port/de-nrw` as the base branch for all
PRs in Steps 1–7 (**never `main`**) and keep all changes strictly inside
`src/rivretrieve/_internal/providers/de_nrw/`, tests, and checked docs (zero
shared-engine modifications on `port/de-nrw`). In
`RivRetrieve/verification-evidence`, target `main` via an effort branch per
that repository's intake and review conventions.

## Inputs, captures, and offline reproducibility

Build the canonical catalogue strictly offline from verified retained originals
only, with zero live HTTP calls during `generate_catalogue.py` execution. Stage
all temporary captures, prepared packages, publication outputs, and independent
`archive fetch` checks **outside source checkouts** per
`docs/maintenance/evidence.md`, and remove temporary staging directories after
SHA-256 verification:

1. **Reuse verified Step 1 originals (`de_nrw-access-2026-12-31-v1`):**
   - Release `505210102` in `RivRetrieve/verification-evidence` (registered on
     `main` in `RivRetrieve/verification-evidence#341`, commit `a1fc908`)
     already retains:
     - `de-nrw-hydro-index`, `de-nrw-hydro-q-index`, `de-nrw-hydro-w-index`;
     - `de-nrw-hydro-stations-csv-zip` (`Hydrologische-Stationen-NRW_EPSG25832_CSV.zip`,
       `281` CP1252 rows = `280` real rows + `1` all-`NA` `Emschereinzugsgebiet_NRW`
       artifact) and `de-nrw-hydro-stations-shape-zip`
       (`Hydrologische-Stationen-NRW_EPSG25832_Shape.zip`, `282` DBF rows +
       explicit `.prj` `ETRS_1989_UTM_Zone_32N` / `EPSG:25832`);
     - `de-nrw-opennrw-hydro-q-ckan`, `de-nrw-opennrw-hydro-w-ckan`,
       `de-nrw-gdide-hydro-q-metadata`, `de-nrw-gdide-hydro-w-metadata`, and
       `de-nrw-govdata-dl-de-zero-2-0` establishing verbatim
       `Datenlizenz Deutschland – Zero – Version 2.0` (`dl-zero-de/2.0`) and
       `"quelle": ""` (`citation = null`).
2. **Capture Step 2 ZIP Central Directory inventory & coordinate-fallback station table (`de_nrw-catalogue-2026-12-31-v1`):**
   - Scan **all `262` `hydro/q/` (`130`) and `hydro/w/` (`132`) ZIP Central
     Directories** listed in `hydro/q/index.json` and `hydro/w/index.json` via
     bounded `HTTP 206 Partial Content` Range requests (e.g., `Range: bytes=-16384`,
     falling back to a wider tail range if any ZIP Central Directory exceeds
     `16 KiB`; ~`3–4 MiB` total instead of downloading `1.39 GiB` in Step 2) to
     retain exact, manifest-bound evidence of every station CSV member filename
     across every catchment and decade.
   - Capture LANUK's `hygon/OpenHygon-Pegel-Stationen_EPSG4326.txt` (same
     publisher LANUK NRW, same `dl-de/zero-2-0` licence; **station table only —
     never `hygon/` observation files**) as the coordinate and station-name
     fallback for post-`2024-06-12` stations present in `hydro/` ZIPs but absent
     from the `2024-06-12` `hydro/` station files (e.g., `4528199000100`
     *Bellersen*, opened `2025-01-01`).
   - Archive paired `.body` / `.receipt.json` members in a new private
     collection (e.g., `de_nrw-catalogue-2026-12-31-v1`), validate via
     `archive validate`, and verify byte parity via an independent
     `archive fetch`.
   - Any maintained capture code inside `src/rivretrieve/_internal/providers/de_nrw/`
     must obtain transport through `build_publisher_transport(resolve_service_policy(...))`
     and respect the `TID251` lint boundary.
3. **Build and archive deterministic `native.parquet` (`de_nrw-catalogue-native-2026-12-31-v1`):**
   - Generate `native.parquet` offline via `CatalogueBuildPlugin` `--native-only`
     from the verified Step 1 and Step 2 collections, publish it as a private
     native collection, and wire `declarations/de_nrw/catalogue.json`,
     `declarations/de_nrw/station_metadata.json`, and `archive/test_bindings.py`
     in `RivRetrieve/verification-evidence` (`main`).

## Station universe, coordinates, and provenance

### Station universe and `station_products.parquet`

- **Include every station that actually has at least one published CSV member in
  the `262` `hydro/q/` or `hydro/w/` ZIP Central Directories.**
- **Drop** the all-`NA` `Emschereinzugsgebiet_NRW` spatial-join artifact row in
  `Hydrologische-Stationen-NRW_EPSG25832.csv` and any station listed in the
  `2024-06-12` station tables that has zero published CSV members across all
  `262` `hydro/q/` and `hydro/w/` ZIPs (document any dropped listed stations in
  `research/de-nrw-source-access.md`).
- **Populate `station_products.parquet` directly from observed ZIP Central
  Directory membership:** a station is associated with `discharge` iff it has a
  member in at least one `hydro/q/` ZIP, and with `stage` iff it has a member
  in at least one `hydro/w/` ZIP. Document honestly that Central Directory
  presence establishes published file association, while non-null observation
  coverage per decade (e.g., all-`NA` placeholder files like Ruhr `1930-1939`)
  depends on the archive contents compiled in Steps 4–5.

### Coordinate provenance and error handling

1. **Primary (`hydro/` CSV + Shapefile, `EPSG:25832` → `EPSG:4326`):**
   - Reconcile `Hydrologische-Stationen-NRW_EPSG25832_CSV.zip` (`280` real rows)
     with `Hydrologische-Stationen-NRW_EPSG25832_Shape.zip` (`282` DBF rows,
     explicit `.prj` `ETRS_1989_UTM_Zone_32N`).
   - Reproject `(KOORDX, KOORDYY)` offline from `EPSG:25832` to `EPSG:4326`
     (`280/280` CSV rows reproject inside NRW with `0` outliers and match
     `46/46` `de_niwis` `DENW` gauges to `0.0 m`). Because `de_nrw` combines
     `EPSG:25832` (`hydro/`), `EPSG:4326` (`OpenHygon` fallback), masked
     `9284500000200`, and archive-only `null`/`unknown` rows, use a
     provider-owned mixed-CRS `FieldConversion` (analogous to `it_sir`'s
     `SirMixedCoordinateConversion` / `SirMixedCrsConversion`) under
     `STATION_CATALOGUE_ORIGINS` (or `PyprojCrsConversion` if no `OpenHygon`
     fallback rows occur).
   - Recover `4589000000100` (*Uchtdorf*, `Kommune: Rinteln`, valid `EPSG:25832`
     coordinates just outside NRW) from the Shapefile if it appears in `hydro/`
     ZIPs.
   - If `9284500000200` (*Stadtlohn_Schanzring*) appears in `hydro/` ZIPs, **do
     not silently rescale** its broken `KOORDX = 356.537` (missing `×1000`);
     preserve verbatim `KOORDX` in `native.parquet` and set canonical
     `latitude = null`, `longitude = null`, `crs = "unknown"`.
2. **Coordinate fallback for post-`2024-06-12` stations (`OpenHygon-Pegel-Stationen_EPSG4326.txt`):**
   - For stations present in `hydro/` ZIPs but absent from both `2024-06-12`
     `hydro/` station tables, fall back to LANUK's
     `OpenHygon-Pegel-Stationen_EPSG4326.txt` (`EPSG:4326` `station_latitude` /
     `station_longitude`, `station_name`, and `catchment_name`) with explicit
     multi-source `AcquisitionProvenance` bindings.
3. **Archive-only historical stations:**
   - Any station present in `hydro/` ZIPs but absent from both `hydro/` and
     `OpenHygon` station tables remains selectable in `stations.parquet` with
     `station_name` derived from the archive CSV filename and
     `latitude = null`, `longitude = null`, `crs = "unknown"`.

## Curated station metadata and sentinel policy

Declare native station metadata in `origins.py` (`STATION_METADATA_FIELDS`) and
author the matching closed-schema review declaration in
`RivRetrieve/verification-evidence` at
`declarations/de_nrw/station_metadata.json` per
`docs/station-metadata-review.md`:

### Shared core mappings

- **`station_name`:** Mapped from `station_name` (`hydro/` CSV/Shape primary,
  `OpenHygon-Pegel-Stationen_EPSG4326.txt` fallback, or archive filename for
  archive-only stations).
- **`water_body_name`:** Absent (`null` — neither `hydro/` station file nor
  `OpenHygon-Pegel-Stationen_EPSG4326.txt` publishes a river-name column;
  document this in `limitations`, not `withheld_fields`).
- **`drainage_area_km2`:** Mapped from `EZG` (`Float64`, `source_unit = "km2"`,
  `NA` → `null`). Following `build_station_metadata_v4` and RivRetrieve v4
  precedent (`se_smhi`, `si_arso`, `it_sir`, `de_rlp`), preserve LANUK's
  published numeric values verbatim in core (including `0.0` on `3` gauges:
  *Bliesheim2*, *Hemer_Hüttenspring*, *Veert*; `lossless=True` omits redundant
  copies from `extra=True`) and document those sentinel gauges explicitly in
  `description`, `STATION_METADATA_NOTICE`, `declarations/de_nrw/station_metadata.json`
  `limitations`, and Step 7 (`docs/providers/de_nrw.md`).
- **`elevation_m` and `elevation_datum`:** Mapped from `Nullpunkt` (`Float64`,
  `source_unit = "m"`, gauge-zero altitude, `NA` → `null`). Following
  RivRetrieve v4 precedent, preserve LANUK's published numeric values verbatim
  in core (including `0.0` on `6` gauges — *Hauenhorst*, *Kinderhaus*,
  *Lasbeck*, *Glörtalsperre_Zu*, *Hemer_Hüttenspring*, *Langenfeld* — and
  `9999.9` on `2766424000100` *Rehringhausen*; `lossless=True` omits redundant
  copies from `extra=True`) and document those sentinel gauges explicitly in
  `description`, `STATION_METADATA_NOTICE`, `declarations/de_nrw/station_metadata.json`
  `limitations`, and Step 7 (`docs/providers/de_nrw.md`). Leave
  `elevation_datum = null` because LANUK does not publish per-station vertical
  datum (`DHHN92` vs. `DHHN2016`).

### Curated `extra=True` columns vs. withheld upstream columns

- **Curated `extra=True` columns:**
  - `Name` (`String`, catchment name from `hydro/` CSV / `catchment_name`
    fallback where applicable), `Betreiber` (`String`, operator),
    `Datenpfleger` (`String`, responsible regional office), `Zweck` (`String`,
    network tier; preserve verbatim `'0'` on `9285291000100` *Haarmühle*),
    `Meldepegel` (`String`, `ja`/`nein` flood-reporting flag), `Errichtung`
    (`Date`, parsed from `YYYYMMDD` — `280/280` valid in CSV), `Kommune`
    (`String`), `Kreis` (`String`), `GewS` (`Float64` or verbatim `String`,
    river stationing km — unit unstated in header, keep `core_column=None`),
    and automatic `source_scopes` when multi-scope metadata partitions apply.
  - Author concise plain-English `description` values only where grounded in
    official LANUK/NRW documentation (leave `description=None` rather than
    guessing from field names) and link official `http`/`https` `reference_url`
    sources.
- **Withheld columns (recorded in `declarations/de_nrw/station_metadata.json`
  `withheld_fields` with rationale):**
  - `Mittelwert` (statistical stage summary with `80` `#NV` and `10` `0`
    values — statistical summaries are withheld under v4 policy);
  - `KOORDX`, `KOORDYY`, `UTMZone` (redundant projected coordinates already
    reprojected to canonical `EPSG:4326`);
  - Shapefile DBF-only `WISKI`, `Hygon` (internal system identifiers with
    `#NV`), and `Info_1` (operational flood-warning threshold);
  - `OpenHygon-Pegel-Stationen_EPSG4326.txt` operational/statistical columns
    (`LANUV_Info_1..3`, `LANUV_MNW`, `LANUV_MW`, `LANUV_MHW`,
    `station_carteasting`, `station_cartnorthing`, `CATCHMENT_SIZE`,
    `DIST_TO_CONFL`, `catchment_no`) if `OpenHygon` is used strictly as a
    coordinate/name fallback.

## Provisional Step 2 products, `provider.json`, and registration

- **Provisional Step 2 products (`series.py`):** Declare the two checked
  products established in Step 1 with established quantity and native unit and
  honest `unknown` Step 3 fields (`frequency`, `statistic`, temporal support /
  `time_zone`, vertical datum) until Step 3
  ([#1778](https://github.com/RivRetrieve/RivRetrieve/issues/1778)) completes
  its multi-decade semantics audit:
  1. `discharge` (`hydro/q/`, native unit `m³/s` → `m3/s`)
  2. `stage` (`hydro/w/`, native unit `cm` → `m`)
- **`provider.json` provenance:**
  - `name`: `"Landesamt für Natur, Umwelt und Klima Nordrhein-Westfalen (LANUK NRW)"`
  - `license`: verbatim German licence identifier matching
    `verified_public_recording` `exact_text` from the retained `open.nrw` /
    GDI-DE / GovData recordings (e.g., `"Datenlizenz Deutschland – Zero – Version 2.0"`).
  - `citation`: `null` (substantiated by `"quelle": ""` in both retained GDI-DE
    ISO 19139 records).
  - `verified_public_recording` `exact_text` must match raw retained German
    bytes verbatim with zero translation or paraphrase.
- **Temporary `CatalogueOnly` registration (`plugin.py`):** Register
  `PLUGIN = ProviderPlugin(provider_id="de_nrw", countries=("DEU",), catalogue=Path(__file__).with_name("catalogue"), observations=CatalogueOnly(), required_credentials=(), service_policies=(...))`
  so `de_nrw` participates in discovery, `metadata_fields.py`, origin
  certification, and lazy-import checks on `port/de-nrw` before Step 5
  ([#1781](https://github.com/RivRetrieve/RivRetrieve/issues/1781)) replaces
  `CatalogueOnly()` with `BulkStore(...)`.

## Verification and handoff

1. **Private archive deliverables (`RivRetrieve/verification-evidence` `main`):**
   - Publish and register `de_nrw-catalogue-2026-12-31-v1` (262 ZIP Central
     Directory captures + `OpenHygon-Pegel-Stationen_EPSG4326.txt`) and
     `de_nrw-catalogue-native-2026-12-31-v1` (`native.parquet`), each validated
     with `archive validate` and independent `archive fetch`.
   - Add `declarations/de_nrw/catalogue.json`,
     `declarations/de_nrw/station_metadata.json`, and `archive/test_bindings.py`
     bindings, and extend `research/de-nrw-source-access.md` with exact Step 2
     station counts, reconciliation deltas (CSV vs. Shapefile vs. `262` ZIPs vs.
     `OpenHygon` fallback), coordinate checks, and sentinel audit.
   - Pass `RivRetrieve/verification-evidence` `pytest -q` and `Check Lockfile`
     CI and merge into `verification-evidence` `main`.
2. **Public deliverables (`RivRetrieve/RivRetrieve` `port/de-nrw`):**
   - Add `src/rivretrieve/_internal/providers/de_nrw/` (`plugin.py`,
     `catalogue_build.py`, `generate_catalogue.py`, `origins.py`, provisional
     `series.py`, and approved packaged v4 `catalogue/` artifacts), focused
     synthetic unit tests (reusing `tests/_synthetic/`), and required test
     enrollments in `tests/test_catalogue_origin_certification.py`
     (`_expected_declarations()` and Pyproj scope check if `PyprojCrsConversion`
     is used directly) and `tests/test_catalogue_lazy_pushdown.py` (updating
     discovered provider count assertions from `46` to `47`).
   - Run `uv run pytest --logic-only`, `uv run ruff check`,
     `uv run python docs/scripts/metadata_fields.py --check` (regenerating
     `docs/station-metadata.md` on `port/de-nrw` if required), and
     `tests/test_catalogue_lazy_pushdown.py`.
   - Run controlled `verify.py` (using exact reviewed SHAs of both repositories,
     and immediately deleting heavy ephemeral `verify.py` subdirectories
     `cache`, `rivretrieve-environment`, `archive-environment`, `home`,
     `evidence`, `test-inputs` after inspecting logs/summaries) covering
     `tests/test_catalogue_origin_certification.py` and
     `tests/source/test_station_metadata_sources.py` for `de_nrw`.
   - Merge the reviewed Step 2 PR into `port/de-nrw` (never `main`).
3. **Public handoff:** Post a concise safe summary on
   [#1777](https://github.com/RivRetrieve/RivRetrieve/issues/1777) reporting
   final station/product counts, coordinate coverage, archive collection IDs,
   and verification outcomes, mark `#1777` complete (closed), and keep `#870`
   marked `- [ ] 🚧`.

Step 2 is complete when the Step 2 archive collections, declarations, and
extended research record are merged on `RivRetrieve/verification-evidence`
`main`, the v4 catalogue builder, packaged artifacts, and `CatalogueOnly`
registration pass logic-only, doc, and controlled `verify.py` origin and
station-metadata checks on `port/de-nrw`, and the safe handoff summary is
posted on `#1777`. Stop at the Step 2 handoff; do not begin Steps 3–7.
