# Sweden: SMHI Hydrological Observations (`se_smhi`) — station catalogue and metadata

Establish Step 2 of the `se_smhi` provider port: archive the small supplemental
Step 2 metadata/sentinel/empty-CSV support originals and deterministically
derived `native.parquet` in `RivRetrieve/verification-evidence`, author the v4
station-metadata review declaration (`declarations/se_smhi/station_metadata.json`),
catalogue declaration (`declarations/se_smhi/catalogue.json`), archive bindings,
and private source-certification tests, extend `research/se-smhi-source-access.md`,
and land a reproducible offline **Format v4** catalogue builder (`origins.py`,
`generate_catalogue.py`), approved packaged catalogue artifacts, `CatalogueOnly`
registration, `docs/station-metadata.md` sync, and public/private verification
on `port/se-smhi`.

Verified completion of the Step 2 work below completes
[#1485](https://github.com/RivRetrieve/RivRetrieve/issues/1485), Step 2 of
[Program #359](https://github.com/RivRetrieve/RivRetrieve/issues/359) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed [Step 1 vision](2026-12-21-se-smhi-source-scope-and-access.md)
([#1484](https://github.com/RivRetrieve/RivRetrieve/issues/1484)).

In `RivRetrieve/RivRetrieve`, target `port/se-smhi` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's own `main` branch and archive-intake conventions
(including `docs/station-metadata-review.md`). Treat earlier exploratory notes
in `#359` strictly as leads; rely only on verified retained originals.

## Inputs, captures, and offline reproducibility

Build the canonical catalogue strictly offline from verified retained originals
only, with **zero live HTTP calls** during `generate_catalogue.py` execution
and **zero mass-downloading** of SMHI station archives:

1. **Reuse verified Step 1 evidence (`se_smhi-access-2026-12-21-v1` and `v2`):**
   - Registered on `RivRetrieve/verification-evidence` `main` in
     `RivRetrieve/verification-evidence#274` (`1adf641`):
     - `se_smhi-access-2026-12-21-v1` (release `491162765`): full
       `parameter/{1,2,10,4}.json` station listings (`697` / `458` / `681` /
       `176` entries → `878` unique stations, zero cross-parameter drift across
       all metadata fields), verbatim Swedish terms (`se-smhi-terms-villkor`,
       `se-smhi-terms-datapolicy`), INSPIRE/ISO 19139 XMLs (`se-smhi-iso-service`,
       `se-smhi-iso-param1-daily-q`, `se-smhi-iso-param2-15m-q`, declaring
       `EPSG:4326`), and genuine observation witnesses (`p1/2357`, `p2/2773`,
       `p10/2357`, `p4/80057`).
     - `se_smhi-access-2026-12-21-v2` (release `491189111`): supplemental
       INSPIRE/ISO 19139 XMLs for parameters `10` (`se-smhi-iso-param10-monthly-q`)
       and `4` (`se-smhi-iso-param4-water-temp`), both declaring `EPSG:4326`,
       plus the gzip CSV witness (`se-smhi-p1-s2357-ca-csv-gzip`).
2. **Capture and archive a small supplemental Step 2 support collection:**
   - Capture politely (anonymous, `User-Agent: RivRetrieve`, serial `>= 1.25 s`
     minimum interval) into one private collection (e.g.,
     `se_smhi-catalogue-<date>-v1`, validated via `python -B -m archive validate`
     and independent `python -B -m archive fetch`) with paired `.body` and
     `.receipt.json` members covering:
     - SMHI's official download portal host page
       (`https://www.smhi.se/data/hitta-data-for-en-plats/ladda-ner-observationer-fran-sjoar-och-vattendrag`)
       and its linked `explorehydroobs` JS bundle (probed at
       `.../explorehydroobs/Bjy01PZ9.js` on `2026-12-21`; discover current hash
       from the host HTML if rotated), which verbatim labels `catchmentSize` as
       `Area (km²)` (both Swedish and English), masks `-9999` as missing (`-`),
       and confirms HydroObs omits `height` and limits `additionalInformation`
       to a pilot test group;
     - SMHI's official API schemas (`https://opendata.smhi.se/xsd/hydroobs_v1.xsd`
       and `https://opendata.smhi.se/xsd/portal.xsd`) and the Docusaurus
       `station` doc chunk (probed at
       `https://opendata.smhi.se/assets/js/88462777.97d60bb4.js` via
       `https://opendata.smhi.se/hydroobs/resources/station`) documenting
       `measuringStations` (`CORE` / `ADDITIONAL`), `owner`, and `active`;
     - edge-case CSV witnesses from `corrected-archive/data.csv`:
       - `(0.0, 0.0)` missing-coordinate stations (`p1/10434` *BARLINGBO* and
         `p2/8` *JOUKSENGI*, whose CSV headers emit empty coordinate slots `;;`
         while serving genuine multi-year observations),
       - `catchmentSize == 0.0` station (`p1/90050` *Hestadbäcken HE 30 VM*,
         serving genuine discharge observations despite zero area), and
       - empty-CSV listing mismatch (`p2/90038` *Hörnefors VM*, listed with
         `from=2010-10-31..to=2015-04-15` yet returning a header-only CSV with
         `0` observation rows).
   - Any maintained capture helper placed under
     `src/rivretrieve/_internal/providers/se_smhi/` must respect `TID251`
     (shared transport helpers only, never direct `requests`/`urllib` imports).
3. **Build and archive `native.parquet` and private declarations:**
   - Generate `native.parquet` deterministically offline from the verified Step
     1 (`v1`, `v2`) and Step 2 support collections and publish it as a private
     native collection (e.g., `se_smhi-catalogue-native-<date>-v1`).
   - Preserve all raw upstream station fields verbatim in `native.parquet` for
     auditability and lineage: `station_id` (`str(id)`), `name`, raw `latitude`,
     raw `longitude`, raw `catchmentName`, raw `catchmentNumber`, raw
     `catchmentSize`, raw `region`, raw `owner`, raw `measuringStations`,
     `active`, per-parameter listing presence and raw `from`/`to` timestamps
     for `{1, 2, 10, 4}`, and per-parameter empirically witnessed non-empty
     observation booleans derived strictly from retained Step 1/Step 2 CSV
     witnesses.
   - Author in `RivRetrieve/verification-evidence`:
     - `declarations/se_smhi/station_metadata.json` (`schema_version: 1`,
       strictly matching `docs/station-metadata-review.md` — never embed
       `station_metadata_review` inside `catalogue.json`);
     - `declarations/se_smhi/catalogue.json`;
     - `se_smhi` archive and declaration bindings in `archive/test_bindings.py`
       (including `DeclarationBinding` mapping
       `maintenance/catalogue/se_smhi/station_metadata.json` to
       `declarations/se_smhi/station_metadata.json`);
     - private source catalogue certification tests certifying Format v4
       `STATION_METADATA_FIELDS`, unit/CRS/sentinel support facts,
       `native.parquet` derivation, and `verify.py --catalogue-inputs` parity;
     - an extension of the single continuing private research record
       `research/se-smhi-source-access.md` documenting Step 2 findings, sentinel
       counts, withheld-field rationales, and verification results.

## Station universe, identity, and coordinates

- **Station universe (`878` unique stations):** Union of all stations listed in
  the four retained Step 1 in-scope parameter listings (`1`: `697`, `2`: `458`
  [`5` not in `1`], `10`: `681` [`0` outside `1`], `4`: `176` [`0` overlap with
  `1`]). Assert cross-parameter identity during `native.parquet` derivation
  (probed on `2026-12-21`: `0/878` stations differ across parameters on any
  station-level metadata field; fail loudly if a future input introduces
  cross-parameter contradictions).
- **`station_id`:** Verbatim string (`str(id) == key`), verified unique with
  zero blanks.
- **Coordinates and CRS (`EPSG:4326`):**
  - Publish **`crs = "EPSG:4326"`** backed directly by all four retained
    INSPIRE/ISO 19139 XML records (`se-smhi-iso-param1-daily-q`,
    `se-smhi-iso-param2-15m-q`, `se-smhi-iso-param10-monthly-q`,
    `se-smhi-iso-param4-water-temp`).
  - Retain all **`872`** valid Sweden coordinates (`55.4497..69.0516°N`,
    `11.3573..24.0427°E`).
  - **Missing-coordinate sentinel `(0.0, 0.0)`:** Keep all **`6`** inactive
    stations carrying `(latitude=0.0, longitude=0.0)` (`10434`, `10334`, `3`,
    `20008`, `10325`, `8`) in `stations.parquet` with **`latitude = null,
    longitude = null`** (never drop them, and never publish `0.0, 0.0`), backed
    by SMHI's own CSV header witnesses (`p1/10434`, `p2/8`) emitting empty
    coordinate slots while serving real observations.

## Format v4 station metadata (`StationMetadataField`)

Publish directly in **Format v4** (`CATALOGUE_FORMAT_VERSION = 4`), declaring
`STATION_METADATA_FIELDS` in `origins.py` so `build_catalogue_metadata` emits
`station_metadata.parquet` and `metadata_fields.json` without a pass-through
`station_metadata.py` wrapper. Every fact in `support_facts` must resolve to a
direct (non-transformation), non-runtime source binding in
`build_inputs.inputs` (`adopted_facts`).

### Shared core mappings

- **`name` → `core_column="station_name"`** (`String`, `extra=False`,
  `878/878` non-null).
- **`catchmentSize` → `core_column="drainage_area_km2"`** (`Float64`,
  `source_unit="km2"`, `extra=False`):
  - Supported verbatim by SMHI's official `explorehydroobs` bundle
    (`catchmentSize:'Area (km²)'` and `e[t]==-9999?'-':...`).
  - **Sentinel masking:** Mask `catchmentSize <= 0.0` to `null` in the packaged
    catalogue — covering the `203` `-9999.0` sentinel rows (`27` in param `1`,
    all `176` in param `4`) and `1` `0.0` row (`90050` *Hestadbäcken HE 30 VM*,
    witnessed serving real discharge) — while keeping raw `catchmentSize`
    verbatim in `native.parquet`.
- **Absent core concepts (unmapped; document in `declarations/se_smhi/station_metadata.json` `limitations`):**
  - `water_body_name`: SMHI HydroObs does not publish local river/stream names
    (`catchmentName` is Sweden's main river basin / *huvudavrinningsområde*,
    shared across dozens of gauges down to `1 km²` tributaries).
  - `elevation_m`: SMHI HydroObs does not publish gauge elevation (confirmed by
    `explorehydroobs` hiding `height` for `Hydroobs` and by `hydroobs_v1.xsd`).

### Exposed provider-specific extras (`extra=True`, `core_column=None`)

- **`catchmentName`** (`String`): main river basin name (*huvudavrinningsområde*);
  normalize empty string `""` (`33` stations) to `null` (raw value preserved in
  `native.parquet`).
- **`catchmentNumber`** (`Int64`): SMHI catchment identifier code (`0` nulls
  and `0` `-9999` values observed; if `-9999` appears on any future rebuild,
  mask to `null` consistent with `explorehydroobs`).
- **`owner`** (`String`): station owner (`SMHI`: `559`, `Extern`: `124`,
  `Extern/SMHI`: `19`, `"-"`: `176`). Preserve **`"-"` verbatim** (do not
  rewrite to `null`) and document in the field description and
  `STATION_METADATA_NOTICE` that `"-"` marks unspecified third-party owners on
  the `176` historical water-temperature stations.
- **`measuringStations`** (`String`): SMHI network classification (`CORE`:
  `666`, `ADDITIONAL`: `212`), linking SMHI's official station documentation
  (`https://opendata.smhi.se/hydroobs/resources/station`).
- **`active`** (`Boolean`): whether SMHI currently marks the station as live,
  linking SMHI's official station documentation.

### Explicitly withheld (`withheld_fields` in `declarations/se_smhi/station_metadata.json`)

- **`region`:** Undocumented, inconsistent internal integer (`catchmentNumber //
  1000` for `541` stations, inconsistent for `76`, `-9999` for `84`, hardcoded
  `1` for all `176` param-4 stations, and hidden in SMHI's `explorehydroobs` UI).
- **`additionalInformation`:** Per-station nested JSON on `station/{id}.json`
  (absent from `parameter/{id}.json`), explicitly limited to a small SMHI pilot
  test group rather than general network metadata.

## Products, availability, and Step 3 boundary

- **Four Step 2 products (`products.parquet`):**
  1. `discharge_daily`: `observed_property = "discharge"`, canonical
     `unit = "m3/s"`, `native_id = "1"`
  2. `discharge_15min`: `observed_property = "discharge"`, canonical
     `unit = "m3/s"`, `native_id = "2"`
  3. `discharge_monthly`: `observed_property = "discharge"`, canonical
     `unit = "m3/s"`, `native_id = "10"`
  4. `water_temperature`: `observed_property = "water_temperature"`, canonical
     `unit = "degC"`, `native_id = "4"`
  - Leave Step 3 physical facts (`frequency`, `statistic`, `period_type`,
    `period_anchor`) as `"unknown"` in `products.parquet`, and supply a minimal
    catalogue-level `source_describer` using
    `generic_source_descriptions(artifact, None)` (`NOT_ESTABLISHED`) so
    `source_series.parquet`, `physical_facts.parquet`, and
    `series_claims.parquet` publish cleanly without pre-empting Step 3
    ([#1486](https://github.com/RivRetrieve/RivRetrieve/issues/1486)).
- **Availability (`station_products.parquet`, `2,012` listed rows across `{1, 2, 10, 4}`):**
  - **`available`:** Only for `(station_id, product_id)` pairs empirically
    witnessed with non-empty observations in our retained Step 1/Step 2 CSV
    originals (`p1/2357`, `p2/2773`, `p10/2357`, `p4/80057`, plus Step 2
    non-empty witnesses `p1/10434`, `p2/8`, `p1/90050`).
  - **`unknown`:** All other listed `(station_id, product_id)` pairs (including
    `p2/90038`, or explicitly noting why listing does not prove non-empty data),
    with a clear `availability_reason` explaining that the station appears in
    SMHI's parameter listing without an exhaustive per-station archive probe
    (avoiding mass downloads of unwindowed archives per SMHI's fair-use policy).
  - **Published record dates:** Leave `published_record_start_date = null` and
    `published_record_end_date = null` in `station_products.parquet` so
    unverified `from`/`to` dates are not presented as guaranteed coverage (raw
    `from`/`to` remain in `native.parquet` for lineage only).

## `provider.json`, terms, and verbatim provenance parity

- **`provider.json`:** Set `license = "CC BY 4.0"` (uniform provider-wide
  `Creative commons Erkännande 4.0 SE` open licence across all four in-scope
  parameters) and `citation = null` (SMHI specifies *"Du ska ange SMHI som
  källa"* without a fixed verbatim citation string; a suggested citation belongs
  in Step 7 user docs).
- **Verbatim `kind="terms"` `SourceStatement`s (`verified_public_recording`):**
  Bind the byte-exact Swedish excerpts from Step 1's `se-smhi-terms-villkor.body`
  and `se-smhi-terms-datapolicy.body` already verified in
  `research/se-smhi-source-access.md`.
- **`STATION_METADATA_NOTICE`:** State SMHI as publisher under `CC BY 4.0 SE`,
  explain `CORE` (`SMHIs stationsnät`) vs. `ADDITIONAL` (`Övriga stationer`)
  and `owner="-"` on historical water-temperature stations, note that
  `catchmentName` is the main river basin (not local river name), note that
  elevation is not published by SMHI HydroObs, and note sentinel masking
  (`(0.0, 0.0)` coordinates and `catchmentSize <= 0.0`).

## Public integration, verification, and handoff

1. **Provider package, registration, and docs sync on `port/se-smhi`:**
   - Add `src/rivretrieve/_internal/providers/se_smhi/` (`__init__.py`,
     `origins.py`, `generate_catalogue.py`, `declaration.py`) exporting
     `build_acquisition_provenance` and `STATION_METADATA_FIELDS` from
     `origins.py` and `build_catalogue` and `write_catalogue` from
     `generate_catalogue.py`.
   - Register `se_smhi` as **`CatalogueOnly`** in
     `src/rivretrieve/_internal/provider_manifest.py`.
   - Copy the verified, reviewed Format v4 catalogue products into
     `src/rivretrieve/data/catalogues/se_smhi/`.
   - Regenerate `docs/station-metadata.md` via
     `uv run python docs/scripts/metadata_fields.py` and verify clean parity
     with `uv run python docs/scripts/metadata_fields.py --check`.
   - Add focused public tests for `se_smhi` catalogue generation, sentinel
     handling (`(0.0, 0.0)`, `-9999.0`, `0.0`, `""`, verbatim `"-"`), offline
     discovery (`rr.stations("se_smhi")`, `rr.metadata_fields("se_smhi")`), and
     origin/lazy-pushdown contracts.
2. **Verification gates (both repositories):**
   - Public (`RivRetrieve/RivRetrieve` on `port/se-smhi`):
     - `uv run pytest --logic-only` (including
       `tests/test_catalogue_origin_certification.py` and
       `tests/test_catalogue_lazy_pushdown.py`),
     - `uv run python docs/scripts/metadata_fields.py --check`,
     - linter/type checks (`ruff`, `mypy` / repo CI checks).
   - Private (`RivRetrieve/verification-evidence` on `main`):
     - `uv run --isolated --frozen python -B -m archive validate --catalogue inventory/collections.json`,
     - independent `archive fetch` byte-parity checks for the new Step 2
       collections,
     - `uv run --isolated --frozen python -B -m pytest -q`,
     - controlled coordinator verification (`verify.py --catalogue-inputs` with
       explicit reviewed public and private SHAs) passing dynamic
       `tests/source/test_station_metadata_sources.py` (strict v4 parity against
       `origins.STATION_METADATA_FIELDS`) and `se_smhi` catalogue rebuild and
       origin certification tests.
3. **Public handoff:**
   - Merge the `RivRetrieve/verification-evidence` PR to `main` and the
     `RivRetrieve/RivRetrieve` PR to `port/se-smhi` (**never `main`**) after
     independent review and passing checks.
   - Post a concise, safe public Step 2 handoff summary on
     [#1485](https://github.com/RivRetrieve/RivRetrieve/issues/1485) (keeping
     private originals out of public issues and this repository), mark `#1485`
     complete (closed), confirm `#870` stays `- [ ] 🚧` (not ticked until Step 8
     merges into `main`), and stop at the Step 2 handoff (`grill-me 1486`).

Step 2 is complete when the Step 2 originals, `native.parquet`, declarations,
and extended `research/se-smhi-source-access.md` are merged in
`RivRetrieve/verification-evidence`, the Format v4 builder, packaged catalogue,
`CatalogueOnly` registration, `docs/station-metadata.md` sync, and tests are
merged on `port/se-smhi`, all public and controlled private verification gates
pass, and the safe public handoff summary is posted on `#1485`. Stop at the
Step 2 handoff; do not begin Steps 3–7.
