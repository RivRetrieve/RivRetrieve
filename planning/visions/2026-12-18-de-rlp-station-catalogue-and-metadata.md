# Germany (Rhineland-Palatinate): LfU RLP Wasserportal (`de_rlp`) — station catalogue and metadata

Establish Step 2 of the `de_rlp` provider port: archived Step 2
catalogue-membership captures and derived `native.parquet` in
`RivRetrieve/verification-evidence`, a reproducible network-free catalogue
builder (`generate_catalogue.py` and `origins.py`), approved packaged
format-v3 catalogue artifacts, descriptive station metadata
(`station_metadata.parquet`), and `CatalogueOnly` registration supporting
offline discovery of the Step 1 scope.

Verified completion of the Step 2 work below completes
[#1353](https://github.com/RivRetrieve/RivRetrieve/issues/1353), Step 2 of
[Program #1302](https://github.com/RivRetrieve/RivRetrieve/issues/1302)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed [Step 1 vision](2026-12-18-de-rlp-source-scope-and-access.md)
([#1352](https://github.com/RivRetrieve/RivRetrieve/issues/1352)).

In `RivRetrieve/RivRetrieve`, target `port/de-rlp` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's own `main` branch and archive-intake conventions.
Treat earlier exploratory notes in `#1302` strictly as leads; rely only on
verified retained originals.

## Inputs, captures, and offline reproducibility

Build the canonical catalogue strictly offline from verified retained originals
only, with zero live HTTP calls during `generate_catalogue.py` execution:

1. **Reuse verified Step 1 evidence (`de_rlp-access-2026-12-18-v1`):**
   - Release `487735483` in `RivRetrieve/verification-evidence` (registered on
     `main` in `RivRetrieve/verification-evidence#233`, commit `f4f7bd05`)
     already retains:
     - `/P/info/messstellen` JSON (`de-rlp-messstellen-json`, 138 stations) and
       CSV (`de-rlp-messstellen-csv`);
     - `/service/lizenz-und-quellenangaben` (`de-rlp-lizenz-page`, declaring
       `CC BY 4.0` and the verbatim German attribution template);
     - `/service/testseite-rest` (`de-rlp-testseite-rest`, explicitly stating
       `Nummer, Name, Gewässer, Pegelnullpunkt und Lage in UTM32 (EPSG:25832).`);
     - `/wasserportal-rlp/nutzungsbedingungen`, `/wasserportal-rlp/impressum`,
       `robots.txt` captures, and Step 1 exclusion witnesses.
2. **Capture and archive Step 2 catalogue-membership inputs:**
   - Capture at conservative serial pacing (`DEFAULT_SERVICE_POLICY`: `>= 1.0 s`
     minimum interval, serial `max_in_flight=1`, `User-Agent: RivRetrieve`)
     through `https://restdienste.rlp-umwelt.de/webservices/lfu/v01/` and
     archive into a new private Step 2 collection (e.g.,
     `de_rlp-catalogue-2026-12-18-v1`) with paired `.body` and `.receipt.json`
     members:
     - a paired snapshot of `/P/info/messstellen` JSON (or reuse Step 1's
       `de-rlp-messstellen-json` if captured on the same day and consistent);
     - exhaustive full-rolling-span station-product membership across all four
       in-scope REST `v01` routes for the `138` canonical stations:
       - `GET .../PTM/Q` (all stations, full ~2-year rolling window; ~89k rows,
         well below the 500k-row cap);
       - `GET .../PTM/W` (all stations, full ~2-year rolling window; ~91k rows);
       - `GET .../P15/Q?start=P14D` (all stations, 14-day window; ~179k rows)
         plus individual full-rolling-span `GET .../P15/Q/{station_id}` checks
         for every canonical station without a non-null observation in `P14D`
         (absent or null-only in `P14D`);
       - `GET .../P15/W?start=P14D` (all stations, 14-day window; ~214k rows)
         plus individual full-rolling-span `GET .../P15/W/{station_id}` checks
         for every canonical station without a non-null observation in `P14D`
         (absent or null-only in `P14D`).
     - Optionally check whether LfU RLP's `Pegelnetz.pdf` or
       `Arten_von_Pegeln.pdf` explicitly states `Pegelnullpunkt` in metres
       (`m`) and retain it if relied upon as additional unit support alongside
       the statutory `DHHN2016`/`DHHN92` metres-above-NHN definition.
   - Any maintained capture helper placed under
     `src/rivretrieve/_internal/providers/de_rlp/` must respect `TID251` (using
     `build_publisher_transport(resolve_service_policy(...))` and
     `close_transport`, never direct `requests`/`urllib` imports).
3. **Build and archive `native.parquet` and private declarations:**
   - Generate `native.parquet` deterministically offline from the verified
     Step 1/Step 2 collections and publish it as a private native collection
     (e.g., `de_rlp-catalogue-native-2026-12-18-v1`), preserving raw source
     fields (`id`, `messstelleNr`, `messstelle`, `gewaesser`, raw `pnp`, parsed
     `pnp_value_m` and `pnp_datum`, raw `EPSG:25832` `rechtswert`/`hochwert`,
     and derived per-product non-null availability booleans across the four
     in-scope routes).
   - Add `declarations/de_rlp/catalogue.json`, add `de_rlp`'s reviewed
     station-metadata entry to `declarations/station_metadata/review.json`, and
     add the private archive bindings and tests required for controlled
     `verify.py --catalogue-inputs` certification in
     `RivRetrieve/verification-evidence`.
   - Extend the single continuing private research record
     `research/de-rlp-source-access.md` with the Step 2 catalogue findings,
     exact membership counts, `pnp` parsing/outlier details, and verification
     results.

## Station universe, identity, and coordinates

- **Station universe (`138` full official registry):** Retain all **138**
  official `/P/info/messstellen` state river gauges in `stations.parquet`
  without RivRetrieve-side station curation (matching `no_nve`, `at_ehyd`,
  `si_arso`, and `pe_senamhi`), including the `9` gauges that currently have no
  active REST observation products.
- **`station_id`:** Store `messstelleNr` as a 10-digit string (verified
  `str(id) == messstelleNr` across all `138/138` stations, `0` duplicates, `0`
  blanks).
- **Coordinates and CRS (`PyprojCrsConversion`):**
  - `/P/info/messstellen` populates projected `rechtswert` and `hochwert` on
    all `138/138` stations, and retained `de-rlp-testseite-rest.body`
    explicitly documents the CRS as **`UTM32 (EPSG:25832)`** (*"Nummer, Name,
    Gewässer, Pegelnullpunkt und Lage in UTM32 (EPSG:25832)."*).
  - Use RivRetrieve's shared `PyprojCrsConversion` (`EPSG:25832` ->
    `EPSG:4326`, `require_complete_pair=True`, `strict_numeric=True`) together
    with `ConstantCrsConversion(..., crs="EPSG:4326", on_missing="unknown",
    require_complete_pair=True, strict_numeric=True)` so all `138/138` stations
    publish `crs = "EPSG:4326"` (pre-capture check placed all 138 stations
    cleanly inside Rhineland-Palatinate: `lon [6.1540, 8.3514]`,
    `lat [48.9900, 50.8247]`, `0` outliers).

## Products, availability, and published record dates

- **Four Step 1 products (`products.parquet`) and minimal Step 2
  `source_describer`:**
  1. `PTM_Q`: `observed_property = "discharge"`, canonical `unit = "m3/s"`,
     `native_id = "PTM/Q"`
  2. `PTM_W`: `observed_property = "stage"`, canonical `unit = "m"`,
     `native_id = "PTM/W"`
  3. `P15_Q`: `observed_property = "discharge"`, canonical `unit = "m3/s"`,
     `native_id = "P15/Q"`
  4. `P15_W`: `observed_property = "stage"`, canonical `unit = "m"`,
     `native_id = "P15/W"`
  - Leave Step 3 physical facts (`frequency`, `statistic`, `period_type`,
    `period_anchor`) as `"unknown"` in `products.parquet` until Step 3
    ([#1354](https://github.com/RivRetrieve/RivRetrieve/issues/1354))
    establishes and certifies them.
  - Supply a minimal catalogue-level `source_describer` using
    `generic_source_descriptions(artifact, None)`
    (`src/rivretrieve/_internal/catalogues/source_descriptions.py`), keeping
    `source_unit` and Step 3 `PhysicalFacts` fields `NOT_ESTABLISHED` so
    `source_series.parquet`, `physical_facts.parquet`, and
    `series_claims.parquet` publish cleanly without pre-empting Step 3.
- **Availability (`station_products.parquet`, `138 × 4 = 552` rows):**
  - **`available`:** The station has at least one verified **non-null**
    observation value for that product across the retained full-rolling-span
    captures (pre-capture audit on 2026-12-18 observed `PTM_Q`: `123`,
    `PTM_W`: `126`, `P15_Q`: `123`, `P15_W`: `129`; union `129/138`; confirm
    exact counts against the retained Step 2 capture).
  - **`unknown`:** The station is absent from the retained full-rolling-span
    capture or has only null values for that product (including the `9`
    zero-product gauges), with a clear `availability_reason`.
  - **`unavailable`:** Not used, since absence during a rolling retention
    window or temporary outage does not prove permanent non-existence.
- **Published record dates and deterministic catalogue dates:**
  - Leave `published_record_start_date` and `published_record_end_date` `null`
    uniformly across all 4 products (REST `v01` publishes rolling windows and
    no station-level record-start metadata).
  - Derive `last_catalogue_check` and `catalogue_version` deterministically
    from the retained capture timestamp(s) recorded in `native.parquet`; no
    build clock enters the descriptor
    ([docs/catalogue-provenance.md](../../docs/catalogue-provenance.md)).

## Descriptive station metadata (`station_metadata.parquet`)

Publish descriptive station metadata through RivRetrieve's shared path
([docs/station-metadata.md](../../docs/station-metadata.md)):

- **`station_name`:** Map `messstelle` (`138/138` populated, `0` blanks, `0`
  duplicates).
- **`water_body_name`:** Map `gewaesser` (`138/138` populated, `0` blanks, `93`
  distinct streams).
- **`drainage_area`:** None (`no_metadata`; `/P/info/messstellen` publishes no
  catchment area).
- **`elevation`:** Expose parsed gauge-zero altitude (`Pegelnullpunkt`)
  `pnp_value_m` (`Float64`, `source_unit = "m"`, parsed from the German
  decimal-comma height in `pnp`; `136/138` populated, `2` `source_null` on
  `2544070800` *Mengerschied B2* and `2679060200` *Zell*) with
  `datum_field = "pnp_datum"`:
  - Preserve explicit vertical datums verbatim: `"DHHN2016"` (`128` stations)
    and `"DHHN92"` (`4` stations).
  - Map the `4` unstated `(-)` datum markers (`2377050700` *Siebeldingen*
    `153,06(-)`, `2378050000` *Neustadt Weinstraße* `135,59(-)`, `2391020900`
    *Bad Dürkheim* `109,925(-)`, `2683080900` *Höllenthal* `116,376(-)`) to
    `pnp_datum = null` so `"-"` is never presented as a vertical datum code
    (while keeping the raw `pnp` string verbatim in `native.parquet`).
  - **Upstream outlier on `2698070000` (*Burgen 2*, *Baybach*):** LfU publishes
    `pnp = "88977(DHHN2016)"` (missing decimal comma for `88,977 m`, while all
    other `135` populated stations lie in `65.932`–`497` m). Preserve
    **`88977.0` verbatim** without silently dividing or editing it (matching
    `si_arso`'s verbatim preservation policy for `99999.99` / `88888.88`), and
    disclose this anomaly explicitly in `STATION_METADATA_NOTICE` and
    `declarations/station_metadata/review.json`.
- **Retained native-only attributes:** Keep raw `id`, raw `pnp`, and raw
  `EPSG:25832` `rechtswert` / `hochwert` in `native.parquet`.

## Provider registration, format-v3 artifacts, and verbatim terms

- **Registration and mandatory `--logic-only` enrollments on `port/de-rlp`:**
  - Register `de_rlp` as `CatalogueOnly` in
    `src/rivretrieve/_internal/providers/de_rlp/declaration.py`, including a
    minimal `catalogue_capture` `PublisherServicePolicy` for
    `https://restdienste.rlp-umwelt.de` using conservative defaults
    (`DEFAULT_SERVICE_POLICY.recommendations`: `1.0 s` minimum interval, serial
    `max_in_flight=1`) as required by `tests/test_provider_service_policies.py`.
  - Enroll `de_rlp` in `BUILTIN_PROVIDER_IDS`
    (`src/rivretrieve/_internal/provider_manifest.py`),
    `ORIGIN_GATE_ENROLLED_PROVIDERS`
    (`src/rivretrieve/_internal/catalogue_origins.py`), and
    `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`
    (`src/rivretrieve/_internal/catalogues/artifact.py`).
  - Add a minimal `docs/providers/de_rlp.md` placeholder satisfying
    `tests/test_documentation.py` (including the `| Request policy |` summary
    row referencing `` `rr.policy("de_rlp")` `` and
    `](../request-policies.md#policies-by-provider)`), regenerate
    `docs/_generated/reference-tables.md` and `docs/request-policies.md` via
    `scripts/generate_reference.py`, regenerate the provider metadata table in
    `docs/station-metadata.md` via `docs/scripts/metadata_fields.py` (after
    creating `docs/providers/de_rlp.md` so provider links render), and update
    any shared contract tests needed for `uv run pytest --logic-only` to pass.
    Leave the complete user guide for Step 7
    ([#1358](https://github.com/RivRetrieve/RivRetrieve/issues/1358)).
- **Packaged format-v3 artifacts:** Commit the complete generated catalogue
  under `src/rivretrieve/_internal/providers/de_rlp/catalogue/`:
  `format.json` (with `provenance_sha256`), `provider.json`,
  `products.parquet`, `stations.parquet`, `station_products.parquet`,
  `source_series.parquet`, `physical_facts.parquet`, `series_claims.parquet`,
  `station_metadata.parquet`, `provenance.json`, all five
  `provenance_*.parquet` relation tables, and `croissant.json`.
- **Provider metadata and verbatim provenance parity:**
  - Populate `ProviderInfoCatalog` fields for `CatalogueOnly`
    (`live_stations=False`, `live_products=False`,
    `live_station_products=False`, `bulk_observations="none"`, deterministic
    `catalogue_version`).
  - Follow `verified_source_terms` / `verified_provider_terms`
    (`src/rivretrieve/_internal/acquisition_provenance.py`) strictly against
    retained `de-rlp-lizenz-page.body`:
    - Set `provider.json["license"] = "CC BY 4.0"` (exact verbatim substring in
      `de-rlp-lizenz-page.body`, backed by a `kind="license"`
      `SourceStatement`).
    - Set `provider.json["citation"] = null`, recording LfU's parameterized
      German attribution template
      (`Landesamt für Umwelt RLP. Lizenz: CC BY 4.0. Abgerufen am [Datum des Abrufs]. Datenstand: [Letzte Änderung]. Link zu den Daten: [URL/GetCapabilities]. Daten verändert: [Art der Veränderung].`)
      verbatim as a `kind="terms"` `SourceStatement` so bracketed placeholders
      are not emitted as a literal `citation` string.
    - Also note the leftover `/service/testseite-rest` `[LIZENZ]` placeholder
      and older `/wasserportal-rlp/nutzungsbedingungen` notice transparently in
      the private research record and metadata notice rather than hiding them.

## Verification and handoff

Step 2 is complete when all of the following are verified on `port/de-rlp` and
`RivRetrieve/verification-evidence` `main`:

1. **Archive collections & private declarations merged:** Step 2 catalogue
   capture collection (`de_rlp-catalogue-...`) and derived native collection
   (`de_rlp-catalogue-native-...`) are published, registered in
   `inventory/collections.json`, verified byte-identical via `archive fetch`,
   and accompanied by `declarations/de_rlp/catalogue.json`,
   `declarations/station_metadata/review.json`, private archive bindings/tests,
   and updated `research/de-rlp-source-access.md` merged on
   `RivRetrieve/verification-evidence` `main`.
2. **Public `port/de-rlp` PR merged & certified:**
   - `uv run pytest --logic-only` passes in `RivRetrieve/RivRetrieve` on
     `port/de-rlp`, including offline discovery (`rr.find(provider="de_rlp", ...)`),
     catalogue schema/origin/provenance/verbatim-statement checks, station
     metadata checks (confirming `138` stations and `552` station-product rows
     in `known_series` / `rr.as_frame(...)`, `129` stations with
     `availability="available"` on at least one product and `9` with
     `"unknown"` across all four, `selection.series` remaining empty with
     `unresolved_inventory` until Step 3 establishes `source_unit`, `88977.0`
     verbatim on `2698070000`, `pnp_datum=null` on the 4 `(-)` stations, and
     `source_null` on the 2 null-`pnp` stations), and documentation checks.
   - Controlled private verification via `verify.py --catalogue-inputs` passes
     on the reviewed public and private revisions, certifying exact
     reproducibility of the packaged catalogue artifacts and station metadata
     review bindings.
3. **Public handoff & tracker:** Post a concise, safe public completion summary
   on [#1353](https://github.com/RivRetrieve/RivRetrieve/issues/1353) (linking
   the merged PRs and stating verified counts and limitations without leaking
   private paths or bodies), update `#870`'s status note on `de_rlp` to reflect
   Step 2 complete / ready for Step 3 (`#1354`), and close `#1353`. Stop at the
   Step 2 handoff; do not begin Steps 3–7.
