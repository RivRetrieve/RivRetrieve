# Germany (Berlin): Wasserportal Berlin (`de_berlin`) — station catalogue and metadata

Establish Step 2 of the `de_berlin` provider port: archive the verified
station-catalogue inputs (`messwerte.php` per-parameter tables and all `118`
station info pages) and deterministic `native.parquet` plus private declarations
and test bindings in `RivRetrieve/verification-evidence`, implement the
reproducible network-free Format v4 catalogue plugin (`catalogue_build.py`,
`generate_catalogue.py`, `origins.py`, provisional `series.py`, and
`CatalogueOnly` `plugin.py`), build and package the approved Format v4 catalogue
artifacts and descriptive station metadata (`station_metadata.parquet`,
`metadata_fields.json`, and updated `docs/station-metadata.md`), and verify
offline discovery and catalogue origin certification.

Verified completion of the Step 2 work below completes
[#1830](https://github.com/RivRetrieve/RivRetrieve/issues/1830), Step 2 of
[Program #338](https://github.com/RivRetrieve/RivRetrieve/issues/338) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed [Step 1 vision](2026-12-31-de-berlin-source-scope-and-access.md)
([#1834](https://github.com/RivRetrieve/RivRetrieve/issues/1834)).

In `RivRetrieve/RivRetrieve`, target `port/de-berlin` as the base branch for all
PRs in Steps 1–7 (**never `main`**) and keep all changes strictly inside
`src/rivretrieve/_internal/providers/de_berlin/`, tests, and checked docs
(`docs/station-metadata.md`); **never modify shared-engine code on
`port/de-berlin`**. In `RivRetrieve/verification-evidence`, target `main` via
an effort branch. Do not initiate external agency correspondence without
explicit maintainer authorization.

## Inputs, captures, and offline reproducibility

Build the canonical catalogue strictly offline from verified retained originals
only, with zero live HTTP calls during `generate_catalogue.py` execution. Stage
all temporary captures, prepared packages, publication outputs, and independent
`archive fetch` checks **outside source checkouts** per
`docs/maintenance/evidence.md`, and delete temporary local staging directories
immediately after SHA-256 parity verification:

1. **Reuse verified Step 1 originals (`de_berlin-access-2026-12-31-v1`):**
   - Release `505641686` in `RivRetrieve/verification-evidence` (registered on
     `main` in `RivRetrieve/verification-evidence#353`) already retains:
     - `de-berlin-tabelle-ow-ms-all`: full `227`-row surface-water station table
       (`ISO-8859-15`, sub-meter `UTM 33N` coordinates, operator, type, water
       body, river kilometer, operational status, and per-station `thema` links);
     - `de-berlin-getting-data-pdf`, `de-berlin-ckan-package-show`,
       `de-berlin-govdata-dl-de-by-2-0`, and `de-berlin-impressum`: establishing
       verbatim `dl-de-by-2.0` terms and CKAN `attribution_text`
       (`"Wasserportal Berlin / [Titel des Datensatzes/ Nummer der Messstelle]"`).
2. **Archive Step 2 catalogue inputs (`de_berlin-catalogue-<YYYY-MM-DD>-v1`):**
   - Retain paired `.body` / `.receipt.json` members with `>= 1.0 s` serial
     pacing covering:
     - `https://wasserportal.berlin.de/messwerte.php?anzeige=tabelle&thema=ows`
       (`105` hosted stage stations in Table 1: `65` Land Berlin `ows` + `40`
       WSV `wws`; Land MV gauge `5811000` *Bolt OP* appears in the page's map
       script with an empty current reading rather than Table 1, and its stage
       membership is established directly by `de-berlin-tabelle-ow-ms-all`'s
       `thema=wws` link, its `station.php?anzeige=i&thema=wws&station=5811000`
       info page with `Pegelnullpunkt = 60.00 m +NHN`, and Step 1's retained
       `de-berlin-xml-5811000-wws-tw` witness, yielding `106` stage gauges in
       total),
     - `https://wasserportal.berlin.de/messwerte.php?anzeige=tabelle&thema=odf`
       (`29` hosted discharge stations: `15` Land Berlin `odf` + `13` WSV `wdf` +
       `1` Land MV `wdf`),
     - `https://wasserportal.berlin.de/messwerte.php?anzeige=tabelle&thema=owt`
       (`65` hosted Land Berlin water-temperature stations: `53` `ows` gauges +
       `12` `owq` stations),
     - Station info pages (`station.php?anzeige=i&thema=<ows|owq|wws>&station=<id>`)
       for all `118` hosted stations, establishing `Pegelnullpunkt (m +NHN)` on
       all `106/106` stage gauges and confirming zero restrictive terms across
       all `41` non-Berlin (`40` WSV + `1` Land MV) stations (clearing the Step 1
       contingency).
   - Validate via `archive validate` and independent `archive fetch` SHA-256
     parity check. If minor live station-count drift occurs on capture day with
     the same schema and open terms, record the delta; pause and escalate on any
     material contradiction (restrictive terms, missing `Pegelnullpunkt` on
     stage gauges, or broken routes).
3. **Archive deterministic `native.parquet` (`de_berlin-catalogue-native-<YYYY-MM-DD>-v1`):**
   - Generate `native.parquet` offline via `CatalogueBuildPlugin` `--native-only`
     from the verified Step 1 and Step 2 collections, publish it as a private
     native collection, and register `declarations/de_berlin/catalogue.json`,
     `declarations/de_berlin/station_metadata.json`, and `archive/test_bindings.py`
     in `RivRetrieve/verification-evidence` (`main`), extending
     `research/de-berlin-source-access.md` with Step 2 findings.

## Station universe, coordinates, and provenance

### Station universe (`118` hosted `UTM 33N` stations)

- Include every row in `de-berlin-tabelle-ow-ms-all` hosted directly on
  `wasserportal.berlin.de` with table link `thema=ows` (`65` Land Berlin
  gauges), `thema=owq` (`12` Land Berlin water-temperature stations), or
  `thema=wws` (`40` WSV gauges + `1` Land MV gauge `5811000` *Bolt OP*) —
  **`118` unique station IDs**, matching the union of `messwerte.php`
  (`ows | odf | owt`) with zero orphans.
- Exclude `14` external-link Land Brandenburg (`GK4`) rows, `56` `Probenahme`
  (`opq`) rows, and `39` `Badegewässerqualität` (`bgqs`, `WGS 84`) rows.
- Preserve `tabelle_ow` `Rechtswert` and `Hochwert` (sub-meter floating-point
  precision on WSV gauges; station info pages round to integers) in
  `native.parquet` and reproject `EPSG:32633 -> EPSG:4326` via
  `PyprojCrsConversion` (`crs = "EPSG:4326"`, verified `0` anomalies across all
  `118` stations: `52.132°–53.514° N`, `12.674°–14.656° E`).

### `provider.json` and provenance terms/attribution

- Follow [docs/catalogue-provenance.md](../../docs/catalogue-provenance.md#provider-maintenance)
  and `PROVIDER_INFO_CATALOG_SCHEMA` (`provider.json` carries `license` and
  `citation`; detailed `SourceStatement(kind="terms")` clauses live in
  `provenance.json` / `croissant.json`, not as a `provider.json` key):
  - `provider.json["license"]`: verbatim `"dl-de/by-2-0"` sourced from
    `SourceStatement(kind="license")` citing `de-berlin-govdata-dl-de-by-2-0`
    (which contains the literal short identifier `dl-de/by-2-0` in clause `(2)`).
  - `provenance.json` / `croissant.json` terms (`SourceStatement(kind="terms")`):
    verbatim German licence clauses `(1)`–`(3)` from
    `de-berlin-govdata-dl-de-by-2-0` (plus CKAN `license_title` / PDF Section
    1.2 supporting statements as needed).
  - `provider.json["citation"]`: verbatim official CKAN `attribution_text`
    `"Wasserportal Berlin / [Titel des Datensatzes/ Nummer der Messstelle]"`
    sourced from `SourceStatement(kind="citation")` citing
    `de-berlin-ckan-package-show`.
  - Every `verified_public_recording` `SourceStatement.exact_text` must be copied
    verbatim from its cited retained recording in the original language and pass
    `verify_provenance_statement_recordings` automatically.

### Curated Format v4 station metadata (`STATION_METADATA_FIELDS`)

Declare in `origins.py` and mirror identically in
`RivRetrieve/verification-evidence` at
`declarations/de_berlin/station_metadata.json`, following the v4 documentation
policy in `docs/maintenance/provider-ports.md` (concise plain-English
`description` + official `http`/`https` `reference_url` where the portal
documents the field; leave `description=None` rather than guessing where the
portal publishes no documentation):

- **Shared core columns (3 populated, 1 absent):**
  - `Messstellenname` (`String`, `core_column="station_name"`, `118/118`):
    official station name from `tabelle_ow` (exact 1:1 parity with station info
    pages).
  - `Gewässer` (`String`, `core_column="water_body_name"`, `118/118`): official
    water-body name from `tabelle_ow`.
  - `Pegelnullpunkt (m +NHN)` (`Float64`, `core_column="elevation_m"`,
    `source_unit="m"`, `106/118` populated on all stage gauges
    `25.32–60.16 m+NHN`; null on the `12` `owq` water-temperature-only
    stations). To avoid emitting a spurious `elevation_datum="NHN"` on the `12`
    `owq` stations that have no `Pegelnullpunkt` (because a single-scope
    constant `datum="NHN"` applies to null-elevation rows in that scope), use
    either a per-row `datum_field` (`datum_dtype="String"`, populated with
    `"NHN"` strictly on the `106` stage gauges and null on the `12` `owq`
    stations, with `datum_support=("source.station.pegelnullpunkt_nhn",)`) or
    `merge_scoped_station_metadata` with a dedicated `106`-station stage-info
    scope. Retain `"NHN"` faithfully without inventing a DHHN realization, and
    state clearly in `description` and `STATION_METADATA_NOTICE` that
    `Pegelnullpunkt (m +NHN)` is gauge-zero altitude rather than ground
    elevation.
  - `drainage_area_km2` remains **null** (unpublished on Wasserportal Berlin and
    Berlin GDI WFS; documented in `limitations`).
- **Curated provider-specific extra columns (`core_column=None`):**
  - `Betreiber` (`String`, `118/118`): operating authority (`Land Berlin`,
    `WSV`, `Land Mecklenburg-Vorpommern`).
  - `Ausprägung` (`String`, `118/118`): hydrometric station classification
    (`Wasserstand`, `Wasserstand | Durchfluss`, `Online-Messstelle`,
    `Messstation`).
  - `Flusskilometer` (`Float64`, `89/118` populated; `""` and `"keine Angabe"`
    mapped to null; `source_unit=None` unless an official retained source
    explicitly states the unit, since the HTML header prints only
    `Flusskilometer` without an explicit unit suffix): river stationing along the
    named water body.
  - `Messstellenstatus` (`String`, `77/118` populated on Land Berlin; null on
    WSV/MV): operational status (`Aktiv`, `Inaktiv`, `Defekt`,
    `Inbetriebnahme`).
- **Withheld upstream fields (recorded in `withheld_fields`):**
  `Messstellennummer`/`Nummer` (promoted to `station_id`), projected UTM 33N
  columns (`Rechtswert`, `Hochwert`, `Projektion`, retained in `native.parquet`
  for `PyprojCrsConversion`), statistical Hauptwerte (`MNW`, `MW`, `MHW`, `HW`,
  `HHW`, `NNW`, `MNQ`, `MQ`, `MHQ`, `HQ`, `HHQ`, `NNQ`), free-text `Anmerkung`,
  duplicate info-page labels (`Messstellenname`, `Messstellenausprägung`),
  internal `station_products` routing/membership flags in `native.parquet`, and
  partial GDI Berlin WFS `a_pegelstandorte` (`62/118` subset + `5` retired
  unlisted gauges).

### Provisional product catalogue (`15` products) and `station_products.parquet`

Declare provisional `SERIES_SPECS` in `series.py` (to be fully certified in
Step 3; keep provisional temporal/datum facts honest and never guess):

- **Stage (`3` products; `106` stations — `65` `ows` + `40` WSV `wws` + `1` MV `wws`):**
  `stage_daily_mean` (`P1D`, `mean`), `stage_monthly_mean` (`P1M`, `mean`),
  `stage_15min` (`PT15M`).
  *Explicit exclusion:* `stage_monthly_min` and `stage_monthly_max` are excluded
  because CSV `mw` stage rounds `m+NHN` to whole integer meters while WaterML
  XML `mw` exports only the `0.01 m` monthly mean.
- **Discharge (`5` products; `29` stations — `15` `odf` + `13` WSV `wdf` + `1` MV `wdf`):**
  `discharge_daily_mean` (`P1D`, `mean`), `discharge_monthly_min` (`P1M`, `min`),
  `discharge_monthly_mean` (`P1M`, `mean`), `discharge_monthly_max` (`P1M`,
  `max`), `discharge_15min` (`PT15M`).
- **Water temperature (`7` products; `65` stations — `53` `ows` + `12` `owq`):**
  `water_temperature_daily_min` (`P1D`, `min`), `water_temperature_daily_mean`
  (`P1D`, `mean`), `water_temperature_daily_max` (`P1D`, `max`),
  `water_temperature_monthly_min` (`P1M`, `min`),
  `water_temperature_monthly_mean` (`P1M`, `mean`),
  `water_temperature_monthly_max` (`P1M`, `max`), `water_temperature_15min`
  (`PT15M`).
- **`station_products.parquet`:** Attach rows strictly for each station's
  verified parameter families (`106×3 + 29×5 + 65×7 = 918` rows: stage from
  `messwerte.php?thema=ows` Table 1 [`105`] union `tabelle_ow` `thema=wws`
  [`+1` for `5811000` *Bolt OP*], discharge from `messwerte.php?thema=odf`
  [`29`], water temperature from `messwerte.php?thema=owt` [`65`]), setting
  `availability="unknown"` with explicit reasons because those tables establish
  station-parameter membership without guaranteeing every individual
  `tw`/`mw`/`ew` aggregation is populated (e.g., inactive stations lack rolling
  5-year `ew`, and some WSV `wws` stations lack `mw`).
- **Plugin registration:** Register `PLUGIN` in `plugin.py` with
  `observations=CatalogueOnly()` and conservative `PublisherServicePolicy`
  (promoted to `LiveStages` in Step 5).

## Verification and completion gate

1. In `RivRetrieve/verification-evidence` (`main` via reviewed PR):
   - Register `de_berlin-catalogue-<YYYY-MM-DD>-v1` and
     `de_berlin-catalogue-native-<YYYY-MM-DD>-v1` in `inventory/collections.json`
     (validated via `archive validate` and independent `archive fetch` SHA-256
     parity check; temporary staging directories deleted immediately after).
   - Author `declarations/de_berlin/catalogue.json`,
     `declarations/de_berlin/station_metadata.json`, `archive/test_bindings.py`,
     and Step 2 notes in `research/de-berlin-source-access.md`.
   - Pass `pytest -q` in `RivRetrieve/verification-evidence`.
2. In `RivRetrieve/RivRetrieve` (`port/de-berlin` via reviewed PR):
   - Add `src/rivretrieve/_internal/providers/de_berlin/` (`__init__.py`,
     `plugin.py`, `catalogue_build.py`, `generate_catalogue.py`, `origins.py`,
     `series.py`, and packaged Format v4 `catalogue/` artifacts), regenerate
     `docs/station-metadata.md` (`uv run python docs/scripts/metadata_fields.py --check`),
     and add focused catalogue unit tests (`tests/test_de_berlin_catalogue.py`)
     plus applicable shared-contract test updates (`tests/test_catalogue_origin_certification.py`,
     `tests/test_catalogue_lazy_pushdown.py`, etc., without touching any
     shared-engine `src/` files).
   - Pass `uv run ruff check`, `uv run ruff format --check`,
     `uv run ty check src`, `uv run pytest --logic-only`, and
     `uv run python docs/scripts/metadata_fields.py --check`.
   - Run controlled `verify.py` against exact reviewed SHAs covering
     `tests/test_catalogue_origin_certification.py` (verifying deterministic
     catalogue rebuild and `verified_public_recording` `exact_text` parity) and
     `tests/source/test_station_metadata_sources.py` (verifying v4 metadata
     declaration parity), then clean heavy ephemeral `verify.py` subdirectories.
3. Post a concise, safe public handoff summary on
   [#1830](https://github.com/RivRetrieve/RivRetrieve/issues/1830), mark Effort
   `#1830` complete (closed), and keep `#870` marked `- [ ] 🚧`.

Step 2 is complete when the Step 2 PRs in both `RivRetrieve/verification-evidence`
(`main`) and `RivRetrieve/RivRetrieve` (`port/de-berlin`) are independently
reviewed, merged, and certified with `verify.py`, and the safe handoff summary
is posted on `#1830`. Stop at the Step 2 handoff; do not begin Steps 3–7 inside
Step 2 PRs.
