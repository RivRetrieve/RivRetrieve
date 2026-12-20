# Germany (Nationwide): BfG/LAWA NIWIS (`de_niwis`) — station catalogue and metadata

Establish Step 2 of the `de_niwis` provider port: archived Step 2
station-metadata and two-pass observation-availability captures plus derived
`native.parquet` in `RivRetrieve/verification-evidence`, a reproducible
network-free catalogue builder (`generate_catalogue.py` and `origins.py`),
approved packaged **Format v4** catalogue artifacts and descriptive station
metadata (`station_metadata.parquet` + `metadata_fields.json`), and
`CatalogueOnly` registration supporting offline discovery of the settled Step 1
scope.

Verified completion of the Step 2 work below completes
[#1438](https://github.com/RivRetrieve/RivRetrieve/issues/1438), Step 2 of
[Program #1375](https://github.com/RivRetrieve/RivRetrieve/issues/1375)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), the Format
v4 station-metadata contract landed on `main` in
[2026-12-20-station-metadata-core-redesign-public-api-and-publication-contract.md](2026-12-20-station-metadata-core-redesign-public-api-and-publication-contract.md),
and the completed [Step 1 vision](2026-12-20-de-niwis-source-scope-and-access.md)
([#1437](https://github.com/RivRetrieve/RivRetrieve/issues/1437)).

In `RivRetrieve/RivRetrieve`, target `port/de-niwis` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's own `main` branch and archive-intake conventions.
Treat earlier exploratory notes in `#1375` strictly as leads; rely only on
verified retained originals.

## Inputs, captures, and offline reproducibility

Build the canonical catalogue strictly offline from verified retained originals
only, with zero live HTTP calls during `generate_catalogue.py` execution:

1. **Reuse verified Step 1 evidence (`de_niwis-access-2026-12-20-v1`):**
   - Release `490198792` in `RivRetrieve/verification-evidence` (registered on
     `main` in `RivRetrieve/verification-evidence#258`, commit `8dc8ad92`)
     already retains:
     - `/api/daten/messstelle` JSON (`de-niwis-messstelle-all`, `700` total
       entries: `395` surface-water gauges + `305` excluded groundwater/spring
       stations);
     - verbatim German CMS JSON recordings of
       `/api/redaktion/seitenlink/NUTZUNGSBEDINGUNGEN`
       (`de-niwis-cms-nutzungsbedingungen`) and
       `/api/redaktion/seitenlink/DATENQUELLEN_UND_LIZENZEN`
       (`de-niwis-cms-datenquellen-lizenzen`) with 7/7 HTML-entity-encoded
       terms substrings verified byte-exact;
     - `/api/redaktion/215` (API docs), `/api/redaktion/227` (FAQ),
       `robots.txt`, and Step 1 exclusion/error witnesses.
2. **Capture and archive Step 2 catalogue-metadata and availability inputs:**
   - Capture anonymously and serially at pacing at least as conservative as
     `DEFAULT_SERVICE_POLICY` (`1.0 s` minimum interval, e.g. `>= 1.2 s`,
     `max_in_flight=1`, `User-Agent: RivRetrieve`) against
     `https://niwis-online.de` and archive
     into a new private Step 2 collection (e.g.,
     `de_niwis-catalogue-2026-12-20-v1`, validated via `python -B -m archive
     validate` and independent `python -B -m archive fetch`) with paired
     `.body` and `.receipt.json` members covering:
     - a paired `/api/daten/messstelle` snapshot (or reuse Step 1's
       `de-niwis-messstelle-all` if captured on the same day and consistent; if
       live surface-water station counts drift slightly under the same open
       licence regimes, record the actual retained counts and note the delta,
       pausing only on a material contradiction);
     - all `395` surface-water `GET /api/daten/stammdaten?messstelleNr=<id>`
       responses (parameterless `/stammdaten` returns `HTTP 400`; retry
       transient network errors cleanly and record any permanent `404` or
       missing response honestly rather than fabricating metadata);
     - official metadata unit support recordings:
       - Glossar `GET /api/redaktion/203` (proving `hoehePnp` in metres `m`:
         *"Der Pegelnullpunkt eines Pegels wird auf das amtliche Höhensystem
         bezogen in Meter über Normalhöhennull (NHN) angegeben."*), and
       - NIWIS frontend bundle chunk containing `{headerName:"EZG-Größe
         [km²]",field:"ezgGroesse"}` (observed at `/chunk-QREYGJ7K.js` on
         2026-12-20; discover the current chunk filename from `/redaktion/seite/215`
         / `main-*.js` if the bundle hash rotates), proving `ezgGroesse` in
         `km²`;
     - **exhaustive two-pass empirical station-product availability** across
       all `395 × 2 = 790` `(station, product)` pairs:
       - **Pass 1 (recent window):** query both `/api/daten/abfluss` and
         `/api/daten/wasserstand` over a short recent window (e.g.,
         `von=2026-11-20&bis=2026-12-19`, ~3 KB/call) for all `395`
         surface-water stations (`790` calls);
       - **Pass 2 (full-span historical fallback):** for every `(station,
         product)` pair that has **`0` finite non-`-777.0` observations** in
         Pass 1 (empty `[]`, `null`-only, or `-777.0`-sentinel-only), query
         `von=1991-01-01&bis=2026-12-19` (keeping `bis - 1991-01-01 < 15,000`
         days so the full history fits in one request) to check whether any
         genuine historical observation exists (recovering historical series
         such as `DESM_DENI3615104` Q with `12,053` real rows `1991–2023-12-31`
         and `DESM_DEBB5873301` W through `2026-06-16`, while ensuring
         all-`-777.0` placeholder series are never marked `available`).
   - Any maintained capture helper placed under
     `src/rivretrieve/_internal/providers/de_niwis/` must respect `TID251`
     (using shared transport helpers, never direct `requests`/`urllib`
     imports).
3. **Build and archive `native.parquet` and private declarations:**
   - Generate `native.parquet` deterministically offline from the verified
     Step 1/Step 2 collections and publish it as a private native collection
     (e.g., `de_niwis-catalogue-native-2026-12-20-v1`), preserving raw
     `/messstelle` and `/stammdaten` surface-water fields (`messstelleNr`,
     `name`, `landcode`, `lizenz`, `gewaesser`, `ezgGroesse`, `hoehePnp`,
     `hoehensystem`, `breite`, `laenge`, `institution`, `betreiber`,
     `urlInstitution`, `urlBetreiber`, `urlMessstelle`, `gkz`, `lageGewaesser`,
     `bemerkung`, raw `/messstelle` & `/stammdaten` `messgroesse` strings for
     lineage) alongside empirical per-product non-sentinel availability
     booleans (`has_abfluss`, `has_wasserstand`) and observed earliest/latest
     non-sentinel dates if useful for research notes.
   - Add `declarations/de_niwis/catalogue.json`, add `de_niwis`'s private
     archive bindings in `archive/test_bindings.py`, and add source catalogue
     certification tests (`tests/source/test_de_niwis_catalogue.py` and
     `tests/test_de_niwis_catalogue_evidence.py`) in
     `RivRetrieve/verification-evidence` certifying Format v4
     `STATION_METADATA_FIELDS`, unit/datum support facts, `native.parquet`
     derivation, and `verify.py --catalogue-inputs` parity. (Note:
     `tests/source/test_station_metadata_sources.py` currently evaluates an
     explicit legacy v3 candidate tuple and does not need modification for
     Format v4 `de_niwis`.)
   - Extend the single continuing private research record
     `research/de-niwis-source-access.md` with the Step 2 catalogue findings:
     exact empirical `abfluss` / `wasserstand` membership counts vs
     `/messstelle.messgroesse`, coordinate bounds and null counts, full
     `hoehensystem` vertical-datum inventory, empirical dtypes and null rates
     for `ezgGroesse`, `hoehePnp`, `gkz`, `lageGewaesser`, and `bemerkung`,
     optional `de_pegelonline` overlap summary if checked, and verification
     results.

## Station universe, identity, and coordinates

- **Station universe (`395` surface-water gauges):** Retain all surface-water
  gauges from `/api/daten/messstelle` (`Abfluss` and/or `Wasserstand`,
  excluding the `305` groundwater/spring stations per Step 1) without
  RivRetrieve-side station curation.
- **`station_id`:** Store `messstelleNr` verbatim as a string (e.g.,
  `DESM_DETH252401`, `DESM_DEMV04803.5`), verifying uniqueness and zero blanks.
- **Coordinates and CRS (`NotPublished` → `crs = "unknown"`):**
  - Preserve `stammdaten.breite` as `latitude` (`Float64`) and
    `stammdaten.laenge` as `longitude` (`Float64`), preserving `null` cleanly
    if any station omits coordinates.
  - Publish **`crs = "unknown"`** using
    `NotPublished(Evidence("https://niwis-online.de/api/redaktion/215"))`
    (single absolute HTTPS URL per `catalogue_origins.py`; additional checked
    sources such as Glossar `/203`, Anwendungshandbuch `/207`, and the frontend
    chunks are documented in `research/de-niwis-source-access.md` and
    supporting provenance inputs), because live inspection on 2026-12-20
    confirmed that none of those NIWIS sources declare a CRS for
    `stammdaten.breite`/`laenge` (`207` mentions only map mouse coordinates in
    `EPSG:3857`). Follow RivRetrieve's strict CRS policy (as in `de_bayern`):
    never guess `EPSG:4326` without an explicit publisher declaration.

## Format v4 station metadata (`StationMetadataField`)

Publish directly in **Format v4** (`CATALOGUE_FORMAT_VERSION = 4`), using
`StationMetadataField` in `origins.py` so `build_catalogue_metadata` emits both
`station_metadata.parquet` and `metadata_fields.json` without a thin
pass-through `station_metadata.py` wrapper:

- **Shared core mappings (5 native fields → 4 core roles + `elevation_datum`):**
  1. `name` (`String`) → `core_column="station_name"`
  2. `gewaesser` (`String`) → `core_column="water_body_name"`
  3. `ezgGroesse` (`Float64`, `source_unit="km²"`, backed by retained frontend
     chunk support fact `"EZG-Größe [km²]"`) → `core_column="drainage_area_km2"`
  4. `hoehePnp` (`Float64`, `source_unit="m"`, backed by retained Glossar
     `/api/redaktion/203` support fact) with `datum_field="hoehensystem"`
     (`datum_dtype="String"`, `datum_support` referencing Glossar `/203` +
     `stammdaten`) → `core_column="elevation_m"` and `elevation_datum`
     (preserving exact native German datum labels such as `DHHN2016`,
     `DHHN 2016`, `DHHN92`, `DHHN85`, `DHHN12`, `DHHN12 (HS130)`, `NHN`,
     `NHN92`, `NN`, `SNN76` verbatim).
- **Provider-specific extra columns (`10` verbatim native fields,
  `core_column=None`, exposed via `rr.metadata(sel, extra=True)`):**
  - Attribution, jurisdiction, and licence: `landcode` (`String`), `lizenz`
    (`String`), `institution` (`String`), `betreiber` (`String`).
  - Agency links and hydrological identifiers: `urlInstitution` (`String`),
    `urlBetreiber` (`String`), `urlMessstelle` (`String`), `gkz` (`Int64` only
    if every non-null value across all `395` stations is a JSON integer without
    string leading zeros; keep `String` if the JSON type is string or any value
    carries leading zeros — verify empirically during Step 2 capture),
    `lageGewaesser` (`String`), `bemerkung` (`String`).
  - Omit any extra column only if empirical inspection reveals a concrete
    structural defect (record any adjustment in `research/de-niwis-source-access.md`);
    if all values of `bemerkung` or `lageGewaesser` are valid nullable strings,
    keep them declared cleanly.
- **Format v4 build-input & export contract (`publication.py:_bind_catalogue_build_inputs_v4`):**
  Every fact named in `StationMetadataField.support_facts` or `datum_support`
  must resolve to a direct (non-transformation), non-runtime source binding
  listed in `build_inputs.inputs` (`adopted_facts`). Export
  `build_acquisition_provenance` and `STATION_METADATA_FIELDS` from
  `origins.py`, and `build_catalogue` and `write_catalogue` from
  `generate_catalogue.py`.
- **Explicitly excluded from station-metadata exposure:**
  - Time-varying summary extremes (`nnw`, `nnwDatum`, `nnq`, `nnqDatum`);
  - Groundwater/spring-only fields (`typKennwert`, `kennwertWasserstand`,
    `messstellentyp`, `ortslage`, `hoeheGok`, `darstellungGok`, `teilraumNr`,
    `teilraumName`);
  - Misleading UI parameter list `messgroesse` (preserved in `native.parquet`
    for lineage only).

## Products, availability, and Step 3 boundary

- **Two Step 1 products (`products.parquet`):**
  1. `abfluss`: `observed_property = "discharge"`, canonical `unit = "m3/s"`,
     `native_id = "abfluss"`
  2. `wasserstand`: `observed_property = "stage"`, canonical `unit = "m"`,
     `native_id = "wasserstand"`
  - Leave Step 3 physical facts (`frequency`, `statistic`, `period_type`,
    `period_anchor`) as `"unknown"` in `products.parquet` until Step 3
    ([#1439](https://github.com/RivRetrieve/RivRetrieve/issues/1439))
    establishes and certifies them.
  - Supply a minimal catalogue-level `source_describer` using
    `generic_source_descriptions(artifact, None)`, keeping `source_unit` and
    Step 3 `PhysicalFacts` fields `NOT_ESTABLISHED` so `source_series.parquet`,
    `physical_facts.parquet`, and `series_claims.parquet` publish cleanly
    without pre-empting Step 3.
- **Availability (`station_products.parquet`, `395 × 2 = 790` rows):**
  - **`available`:** At least one verified finite non-`-777.0` observation was
    observed for `(station, product)` in Pass 1 or Pass 2.
  - **`unknown`:** No finite non-`-777.0` observation was observed across
    Pass 1 and Pass 2 (empty `[]`, `null`-only, or `-777.0`-sentinel-only). Do
    not mark `unavailable` without an explicit publisher permanence claim, and
    do not copy `/messstelle.messgroesse` into `availability`.
  - **Published record dates:** Leave `published_record_start_date = null` and
    `published_record_end_date = null` in `station_products.parquet` (any
    observed earliest/latest non-sentinel dates may be kept in `native.parquet`
    for research notes only; pre-1991 reach and `T-1` boundary semantics belong
    to Step 4 `#1440`).

## `provider.json`, terms, and verbatim provenance parity

- **Leave `provider.json["license"] = null` and `provider.json["citation"] = null`:**
  `de_niwis` aggregates four distinct per-station open licences
  (`dl-zero-de/2.0`, `dl-by-de/2.0` / `dl-de/by-2-0`, `cc-by/4.0`,
  `cc by-sa 3.0`) across 15 authorities with a parameterized attribution rule
  (`„[Name der Behörde]“`), and raw CMS JSON recordings encode umlauts as HTML
  entities. Follow `docs/maintenance/provider-ports.md`: leave `license` and
  `citation` as `null` when no single short provider-wide identifier or static
  citation applies.
- **Record verbatim `kind="terms"` `SourceStatement`s (`verified_public_recording`):**
  Bind `NUTZUNGSBEDINGUNGEN` §3.2 and `DATENQUELLEN_UND_LIZENZEN` German
  excerpts from Step 1's `de-niwis-cms-nutzungsbedingungen.body` and
  `de-niwis-cms-datenquellen-lizenzen.body`. Note how
  `verify_provenance_statement_recordings()` (`acquisition_provenance.py`)
  validates `application/json` recordings: it parses JSON via `json.loads(...)`,
  joins string values (`_collect_json_strings`), and applies NFKC + whitespace
  collapse + `.casefold()` **without** decoding HTML entities or stripping HTML
  tags. Therefore `exact_text` must match the decoded JSON string values
  (preserving HTML entities such as `&auml;`/`&uuml;` verbatim as present
  inside the JSON string, without raw JSON backslash escapes).
- **`STATION_METADATA_NOTICE`:** Clearly state NIWIS's publisher identity, the
  per-station multi-licence structure exposed via `lizenz` and `institution`
  extra columns, the `cc by-sa 3.0` ShareAlike condition on the 10 gauges
  (`9 DEMV` + `DESM_DEXX581000`), the upstream `DATENQUELLEN_UND_LIZENZEN`
  prose-card discrepancy, and that `hoehePnp` is gauge-zero elevation
  (*Pegelnullpunkt*) above `hoehensystem` rather than ground elevation.

## Public integration, verification, and handoff

1. **Provider package, registration, and shared-gate alignment on `port/de-niwis`:**
   - Add `src/rivretrieve/_internal/providers/de_niwis/` (`__init__.py`,
     `origins.py`, `generate_catalogue.py`, `declaration.py` with
     `CatalogueOnly()` and baseline `service_policies` using
     `DEFAULT_SERVICE_POLICY` on `https://niwis-online.de` so `rr.policy("de_niwis")`
     works immediately, and the approved packaged Format v4 `catalogue/`
     directory: `format.json`, `provider.json`, `products.parquet`,
     `stations.parquet`, `station_products.parquet`, `source_series.parquet`,
     `physical_facts.parquet`, `series_claims.parquet`,
     `station_metadata.parquet`, `metadata_fields.json`, `provenance.json`,
     `provenance_*.parquet`, `croissant.json`).
   - Register `de_niwis` in `src/rivretrieve/_internal/provider_manifest.py`
     (`CatalogueOnly()` until Step 5 `#1441`),
     `src/rivretrieve/_internal/catalogue_origins.py`
     (`ORIGIN_GATE_ENROLLED_PROVIDERS`), and
     `src/rivretrieve/_internal/catalogues/artifact.py`
     (`ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`).
   - Add a minimal Step 2 placeholder `docs/providers/de_niwis.md` (with the
     opening summary and `| Request policy |` row so `tests/test_documentation.py`
     stays green; replaced with full user docs in Step 7 `#1443`) and
     regenerate `docs/_generated/reference-tables.md` (`scripts/generate_reference.py`),
     `docs/station-metadata.md` (`docs/scripts/metadata_fields.py`), and
     `docs/request-policies.md` so all doc/policy reference checks stay green.
2. **Tests, Format v4 coexistence, and controlled verification:**
   - Enroll `de_niwis` in `tests/test_catalogue_origin_certification.py` (using
     the selection-driven recording branch, updating `expected_names` to
     include `metadata_fields.json` for Format v4 catalogues, and registering
     `NotPublished(Evidence("https://niwis-online.de/api/redaktion/215"))`
     together with `tests/test_data/catalogue_origin_evidence_receipts.json` in
     `RivRetrieve/verification-evidence` and the receipt sets in
     `tests/test_catalogue_origin_certification.py`), plus `tests/_provenance.py`,
     `tests/test_packaging_carries_catalogues.py`, and
     `tests/test_internal_catalogue_origins.py`.
   - Because `de_niwis` is the first built-in provider packaged in Format v4
     while the 31 existing built-ins remain on Format v3 until `#1426`, update
     shared manifest-wide tests that currently assume every built-in provider
     is Format v3 (`tests/test_catalogue_lazy_pushdown.py`,
     `tests/test_catalogue_descriptor.py`, `tests/test_station_metadata.py`,
     `tests/test_station_metadata_areas.py`, and
     `tests/test_catalogue_evidence.py`) to branch cleanly on
     `catalogue_format_version in {3, 4}` without weakening any v3 guarantees
     for existing providers.
   - Add focused offline tests (`tests/test_de_niwis_catalogue.py`) covering
     `rr.find("de_niwis")`, `rr.metadata(..., extra=False)`,
     `rr.metadata(..., extra=True)` (verifying per-station `lizenz`,
     `institution`, `betreiber`, `landcode`, `gkz`, etc.),
     `rr.metadata_fields("de_niwis")`, `rr.describe("de_niwis")`,
     `rr.policy("de_niwis")`, `crs="unknown"`, empirical `station_products`
     availability, and `CatalogueOnly` observation refusal.
   - Verify `tests/test_station_metadata_packaging.py`,
     `tests/test_station_metadata_v4.py`, `tests/test_catalogue_lazy_pushdown.py`,
     `tests/test_catalogue_descriptor.py`, `tests/test_station_metadata.py`,
     `tests/test_station_metadata_areas.py`, `tests/test_catalogue_evidence.py`,
     `tests/test_provider_service_policies.py`,
     `tests/test_reference_contracts.py`, `tests/test_documentation.py`, and
     `tests/test_package.py` pass on `port/de-niwis`.
   - Run controlled `verify.py --catalogue-inputs` from
     `RivRetrieve/verification-evidence` against the exact reviewed SHAs of
     both repositories and confirm all `de_niwis` certification checks pass
     with zero skips or missing inputs.
3. **Completion handoff:**
   - Merge the `RivRetrieve/verification-evidence` Step 2 PR to `main` and the
     `RivRetrieve/RivRetrieve` Step 2 PR to `port/de-niwis` (**never `main`**),
     confirming all checks pass on the actual merged targets.
   - Post a concise, safe public handoff summary on
     [#1438](https://github.com/RivRetrieve/RivRetrieve/issues/1438) (keeping
     private originals out of public issues), mark `#1438` complete (closed),
     and update `#870`'s status note to reflect Step 2 progress while keeping
     `- [ ] 🚧` (not ticked until Step 8 merges into `main`).

Step 2 is complete when the Step 2 archive collections, `native.parquet`,
private declarations/certifiers, extended `research/de-niwis-source-access.md`,
reproducible offline Format v4 catalogue builder, packaged artifacts,
`CatalogueOnly` registration, public and controlled `verify.py` tests, and safe
public handoff on `#1438` are all merged and verified. Stop at the Step 2
handoff; do not begin Steps 3–7.
