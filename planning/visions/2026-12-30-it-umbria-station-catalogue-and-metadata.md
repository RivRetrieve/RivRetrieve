# Italy (Umbria): Regione Umbria Servizio Idrografico (`it_umbria`) — station catalogue and metadata

Establish Step 2 of the `it_umbria` provider port: capture the bounded Step 2
CRS-attestation originals (`sirstazionimeteo.rdf` and `sirstazionimeteo.kml`)
and deterministically derived `native.parquet` in
`RivRetrieve/verification-evidence`, author the Format v4 station-metadata
review declaration (`declarations/it_umbria/station_metadata.json`), catalogue
selection declaration (`declarations/it_umbria/catalogue.json`), and archive
test bindings, extend `research/it-umbria-source-access.md`, and land a
reproducible strictly offline **Format v4** catalogue builder
(`catalogue_build.py`, `origins.py`, `generate_catalogue.py`), `CatalogueOnly`
`ProviderPlugin` registration (`plugin.py`), approved packaged catalogue
artifacts, `docs/station-metadata.md` sync, and public/private verification on
`port/it-umbria`.

Verified completion of the Step 2 work below completes
[#1669](https://github.com/RivRetrieve/RivRetrieve/issues/1669), Step 2 of
[Program #1602](https://github.com/RivRetrieve/RivRetrieve/issues/1602)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed [Step 1 vision](2026-12-30-it-umbria-source-scope-and-access.md)
([#1668](https://github.com/RivRetrieve/RivRetrieve/issues/1668), PR `#1684`).

In `RivRetrieve/RivRetrieve`, target `port/it-umbria` as the base branch for
all PRs in Steps 1–7 (**never `main`**), and keep all provider code strictly
inside `src/rivretrieve/_internal/providers/it_umbria/`, tests (including
all-provider test registry entries), and generated reference docs
(`docs/station-metadata.md`, `docs/_generated/reference-tables.md`) — **zero
shared-engine edits on `port/it-umbria`**. Built-in providers and offline
catalogue builders are discovered automatically from `plugin.py`
(`PLUGIN = ProviderPlugin(...)`) and `catalogue_build.py`
(`CATALOGUE_PLUGIN = CatalogueBuildPlugin(...)`) without editing central
manifest or certification lists. In `RivRetrieve/verification-evidence`, target
`main` and follow `docs/intake.md` and `docs/station-metadata-review.md`.

## Inputs, captures, and strictly offline reproducibility

Build the canonical catalogue strictly offline from verified retained originals
only, with **zero live HTTP calls** during `generate_catalogue.py` /
`catalogue_build.py` execution (reading verified inputs through
`RetainedInputReceipt`):

1. **Reuse verified Step 1 evidence (`it_umbria-access-2026-12-30-v1`):**
   - Merged on `RivRetrieve/verification-evidence` `main` in
     `RivRetrieve/verification-evidence#314`
     (`e67e2acc6b2f7992782f3fe51e865193f96f36bc`, release `503997796`, manifest
     SHA-256
     `86cd8203b496c3b94dcc3809ee71a737676c2a7346c8c6ba9b17437fcc0631a9`):
     - `it-umbria-portata-storico-daily-zip` (`43` discharge stations) and
       `it-umbria-livello-storico-daily-zip` (`57` stage stations, superset of
       all `43` discharge stations): authoritative station universe,
       observation-backed availability, clean `COMUNE`, `NOME_STAZIONE`, and
       native `LATITUDINE` / `LONGITUDINE` coordinates.
     - `it-umbria-elenco-stazioni` (`128` rows, `2021-09-06`),
       `it-umbria-elenco-sensori` (`576` rows, `2021-09-06`),
       `it-umbria-tracciato-stazioni`, `it-umbria-tracciato-portata`, and
       `it-umbria-tracciato-livello`: descriptive station metadata (`PROVINCIA`,
       `LOCALITA`) and official field dictionaries.
     - `it-umbria-terms-notelegali` (`responses/notelegali.html`),
       `it-umbria-ckan-portata-storico`, `it-umbria-ckan-livello-storico`, and
       `it-umbria-ckan-sir-stazioni-meteo`: verbatim Italian licence, terms,
       and attribution recordings.
2. **Capture and publish a bounded Step 2 CRS support collection:**
   - Capture politely (`User-Agent: RivRetrieve`, anonymous HTTPS `GET`, serial
     pacing) into a manifest-bound collection
     (`it_umbria-catalogue-2026-12-30-v1`, validated via `archive validate` and
     independent `archive fetch` SHA-256 byte-parity check to a fresh directory
     outside source checkouts, removing staging directories immediately
     afterward) with paired raw bodies and HTTP receipts:
     - `sirstazionimeteo.rdf` (`2022-12-19`, `602 KB`, resource
       `189f1d68-0fd0-4cdd-bade-282299b7ad94` in `sir_stazioni_meteo`);
     - `sirstazionimeteo.kml` (`2022-12-19`, `153 KB`, resource
       `b129af14-d502-4489-973c-a83f5dfa48f3` in `sir_stazioni_meteo`).
   - Both distributions explicitly attest
     `https://w3id.org/italia/onto/CLV/coordinateSystem = "WGS84"` across all
     `128` registry stations (proving `crs="EPSG:4326"` for
     `ConstantCrsConversion`), while adding no extra metadata columns (KML
     elevation z-values are literal `0.000000` placeholders).
   - Note that external Regione Umbria web portals probed on `2026-12-30`
     (`servizioidrografico.regione.umbria.it` and `annali.regione.umbria.it`
     returned 219-byte blank stubs; `www.regione.umbria.it` timed out;
     `www.cfumbria.it` reset TLS) are unreachable/blank, making
     `dati.regione.umbria.it` CKAN the sole authoritative programmatic metadata
     source.
3. **Build and publish deterministic `native.parquet` (`it_umbria-native-2026-12-30-v1`):**
   - Run the offline `--native-only` handoff from the verified retained
     originals to materialize the deterministic `native.parquet` table, package
     and publish it as a derived collection in `RivRetrieve/verification-evidence`
     with exact lineage to the Step 1/Step 2 inputs, and verify via
     `archive validate` and `archive fetch` byte parity.

## Settled station universe and exclusions

Reconcile the `57` stations present in `livello-storico` (exact superset of all
`43` stations in `portata-storico`) against `Elenco Stazioni` (`56/57` matched
with `0` coordinate differences and `0` station-name differences; `913200`
*Terria di Contra* is absent from `sir_stazioni_meteo` CSV, KML, and RDF):

- **Kept (`52` flowing-water stations):**
  - **`43` discharge + stage (`Q+H`) stations**, including `74000` *Anguillara*
    (flowing engineered tributary inflow conveying Torrente Tresa runoff into
    Lake Trasimeno, gauged for daily discharge since `2004` and stage since
    `1992`, consistent with `it_arpae` retaining flowing canal/tributary
    gauges).
  - **`9` stage-only (`H`) river and tributary stations:** `80800` *Nera
    Montoro*, `143000` *Tevere ad Alviano*, `354800` *Castiglione in Teverina*,
    `913200` *Terria di Contra*, `913300` *Scheggino*, `347400` *Macerone*,
    `451100` *Paganico*, `451200` *Ponte Tresa*, and `521600` *Tresa*.
- **Excluded (`5` verified non-river stage-only stations):**
  - Lake Trasimeno lake-level gauges: `74200` *Polvese 1* (Isola Polvese ferry
    pier), `75000` *S.Savino*, and `485300` *Monte del Lago*.
  - Hydroelectric diversion tunnel/canal: `151800` *Canale Medio Nera*
    (*Piediluco*).
  - Flood-retention basin: `407200` *Cassa Molino di Bagni* (*Orvieto*).
- **Excluded (`5` registry-only hydrometric stations with `0` observation rows
  in `storico` ZIPs):** `27000` *Bastia Umbra*, `77400` *Todi-Naia*, `152000`
  *Foligno*, `152200` *Piediluco*, and `407300` *Cassa Pian di Morrano* (never
  infer observation availability from `Elenco Sensori` alone), plus all
  meteorological-only stations in `sir_stazioni_meteo`.
- **Border overlap with `it_sir`:** Already verified `0` duplicate stations
  against `it_sir`'s `223` stations on `main` (closest cross-border pair is
  `1.93 km`: `451200` *Ponte Tresa* vs. `TOS03004505`).

## Coordinates, Format v4 station metadata, products, and terms

- **Station identity and coordinates:**
  - `station_id`: decimal string of `ID_STAZIONE` (e.g., `"45300"`, `"913200"`).
  - `latitude`, `longitude`: native decimal degrees from `LATITUDINE` and
    `LONGITUDINE` in the admitted daily `storico` ZIPs (`0` diffs against
    `Elenco Stazioni` across all `56` matched stations; also provides
    coordinates for `913200`).
  - `crs`: `"EPSG:4326"`, declared via `ConstantCrsConversion` backed by the
    retained `sirstazionimeteo.rdf` / `sirstazionimeteo.kml` `WGS84`
    attestation across all `128` registry stations (covering `56/57`
    observation stations with `0` coordinate diffs against the ZIP
    `LATITUDINE`/`LONGITUDINE` columns, with `913200` *Terria di Contra*
    sharing that same verified observation-ZIP schema and `tracciatorecord.csv`
    definition).
- **Core station metadata:**
  - `NOME_STAZIONE` → core `station_name` (`52/52` populated).
  - `water_body_name`, `elevation_m`, `elevation_datum`, and
    `drainage_area_km2` are **not published** on CKAN and remain `null` in core
    (do not fabricate water-body names from free-text `LOCALITA` or map
    placeholder KML `0.000000` z-values to elevation).
- **Curated `extra=True` station metadata (`StationMetadataField` in
  `origins.py` + `declarations/it_umbria/station_metadata.json`):**
  - `COMUNE` (`String`, `52/52`): sourced from the clean ASCII uppercase
    `COMUNE` column in the admitted observation ZIPs (avoiding HTML-entity and
    UTF-8 mojibake corruption observed on 5 rows in `Elenco Stazioni`, such as
    `CITT&Agrave; DELLA PIEVE` and `CITTÃ€ DI CASTELLO`).
  - `PROVINCIA` (`String`, `51/52`): sourced verbatim from `Elenco Stazioni`
    (`PG` or `TR`; `null` for `913200` *Terria di Contra*, which is absent from
    `Elenco Stazioni`).
  - `LOCALITA` (`String`, `50/52`): sourced verbatim from `Elenco Stazioni`
    with blank strings normalized to `null` (`null` for `913300` *Scheggino*
    and `913200` *Terria di Contra*).
  - Each field carries a concise plain-English `description` and official
    `dati.regione.umbria.it` CKAN dataset `reference_url` (`http`/`https`).
  - **Withheld raw fields (recorded with reasons in
    `declarations/it_umbria/station_metadata.json`):** `_id` (CKAN internal
    surrogate key), `ID_STAZIONE` (redundant with `station_id`),
    `LAT`/`LON`/`LATITUDINE`/`LONGITUDINE` (redundant with core
    `latitude`/`longitude`), sensor-level columns (`ID_SENSORE`,
    `ID_SENSORE_DETTAGLIO`, `ID_TIPOLOGIA_SENSORE`, `STRUMENTO`,
    `TIPO_STRUMENTO`, `UNITA_MISURA`, `STATO_SENSORE` — sensor/series
    attributes rather than station attributes), and corrupted
    `Elenco Stazioni.COMUNE` (superseded by clean observation-ZIP `COMUNE`).
- **Initial `products.parquet` / `station_products.parquet` (`6` daily
  statistic products, `285` station-product pairs):**
  - Declare all `6` daily statistic products matching `tracciatorecord.csv`:
    - `discharge_daily_mean` (`AVGDAY`), `discharge_daily_min` (`MINDAY`),
      `discharge_daily_max` (`MAXDAY`) across the `43` discharge stations
      (source unit `mc/s`, canonical unit string `"m3/s"`);
    - `stage_daily_mean` (`AVGDAY`), `stage_daily_min` (`MINDAY`),
      `stage_daily_max` (`MAXDAY`) across all `52` kept stations (`"m"`).
  - Leave all unverified Step 3 `PhysicalFacts` fields — `time_zone`,
    `vertical_reference`, `vertical_datum`, `period_type`/`temporal_support`,
    `period_anchor`/`timestamp_anchor`, and `day_definition` — honestly
    unset/`unknown` (`NOT_ESTABLISHED`) pending Step 3 formal verification
    (`#1670`); Step 3 may refine series/variant, temporal, or vertical-datum
    facts if evidence establishes them.
- **Provider terms and attribution (`provider.json`):**
  - Bind a `SourceStatement(kind="license", verification_status="verified_public_recording", exact_text="CC-BY 4.0", ...)`
    to `provider.license` backed by retained `responses/notelegali.html`
    (which states `"CC-BY 4.0"` verbatim with a space, not hyphenated
    `"CC-BY-4.0"`), so `provider.json["license"] == "CC-BY 4.0"` matches
    `verified_catalogue_terms["license"]` verbatim.
  - Pair it with verbatim Italian `kind="terms"` and `kind="citation"`
    `SourceStatement` entries backed by retained `responses/notelegali.html`
    (and CKAN `package_show` JSONs as supporting context in
    `it_umbria-access-2026-12-30-v1`), satisfying automatic
    `verified_public_recording` `exact_text` parity in
    `tests/test_catalogue_origin_certification.py` (never place translations,
    paraphrases, or RivRetrieve-authored notes in `exact_text`).

## Step 2 deliverables and evidence of success

1. **Private archive evidence, declarations, and research record
   (`RivRetrieve/verification-evidence`, PR targeting `main`, independently
   reviewed):**
   - Publish `it_umbria-catalogue-2026-12-30-v1` (`sirstazionimeteo.rdf` +
     `sirstazionimeteo.kml` + receipts) and deterministic
     `it_umbria-native-2026-12-30-v1` (`native.parquet`), register both in
     `inventory/collections.json`, verify `archive validate` and independent
     `archive fetch` SHA-256 byte parity, and delete temporary local staging
     directories immediately afterward.
   - Author `declarations/it_umbria/catalogue.json` and
     `declarations/it_umbria/station_metadata.json` (conforming to
     `docs/station-metadata-review.md`), and wire `archive/test_bindings.py`
     (and any required private verifier hooks) so controlled `verify.py`
     executes both `RivRetrieve/RivRetrieve`'s
     `tests/test_catalogue_origin_certification.py` and
     `RivRetrieve/verification-evidence`'s
     `tests/source/test_station_metadata_sources.py` for `it_umbria`.
   - Extend `research/it-umbria-source-access.md` with the Step 2
     station-by-station audit (`52` kept vs. `5` non-river excluded vs. `5`
     registry-only excluded, including recording the partner-operator check
     carried forward from Step 1), `Elenco Stazioni` reconciliation (including
     `913200` and the `COMUNE` mojibake finding), `WGS84` RDF/KML CRS
     attestation, metadata curation rationale, and Step 3–4 unknowns.
   - Pass `uv run --isolated --frozen python -B -m archive validate --catalogue inventory/collections.json`
     and `uv run --isolated --frozen python -B -m pytest -q`.
2. **Public catalogue builder, `CatalogueOnly` plugin, packaged artifacts, and
   verification (`RivRetrieve/RivRetrieve`, PR targeting `port/it-umbria`,
   independently reviewed):**
   - Implement strictly inside `src/rivretrieve/_internal/providers/it_umbria/`:
     `__init__.py`, `plugin.py` (`PLUGIN = ProviderPlugin(provider_id="it_umbria", countries=("ITA",), catalogue=..., observations=CatalogueOnly(), ...)`),
     `catalogue_build.py` (`CATALOGUE_PLUGIN = CatalogueBuildPlugin(...)`),
     `origins.py`, `generate_catalogue.py`, `series.py` (supplying
     `BuiltCatalogue.source_descriptions` directly; omit premature `config.py`
     in Step 2), and approved packaged Format v4 `catalogue/*` artifacts (zero
     shared-engine edits).
   - Sync generated reference docs:
     - `docs/station-metadata.md` via
       `uv run python docs/scripts/metadata_fields.py --write` (and verify
       `--check`);
     - `docs/_generated/reference-tables.md` via
       `uv run python scripts/generate_reference.py`.
   - Add focused offline/synthetic tests covering station filtering (`52` kept,
     `5` non-river excluded, `5` registry-only excluded, `913200` null
     `PROVINCIA`/`LOCALITA`, clean `COMUNE`), catalogue discovery
     (`rr.find(provider="it_umbria", ...)` returning `52` stations and `285`
     station-product pairs), and `rr.metadata_fields("it_umbria")`, and update
     existing all-provider test registries (`tests/test_package.py`,
     `tests/test_station_metadata_areas.py`, `tests/test_catalogue_evidence.py`)
     for `it_umbria`.
   - Verify passing `tests/test_catalogue_lazy_pushdown.py`,
     `tests/test_provider_architecture_contracts.py`, `tests/test_package.py`,
     `tests/test_station_metadata_areas.py`, `tests/test_catalogue_evidence.py`,
     `tests/test_documentation.py::test_generated_reference_is_current`, and
     the full `uv run pytest --logic-only` suite excluding only the three
     pre-Step-5/7 doc-policy assertions that currently require `service_policies`
     and `docs/providers/<provider>.md` for every `BUILTIN_PROVIDER_IDS` entry
     without exempting `CatalogueOnly()`
     (`test_provider_pages_document_request_policy_consistently`,
     `test_service_policies_generator_surfaces_all_services_bounds_and_drift`,
     and `test_request_policies_page_renders_all_services` — do not pull Step 5
     `service_policies` or Step 7 user docs into Step 2, and do not weaken
     `tests/test_documentation.py` or `tests/test_reference_contracts.py` on
     `port/it-umbria`).
   - Run controlled `verify.py` acceptance against the reviewed
     `verification-evidence` and `port/it-umbria` revisions covering
     `RivRetrieve/RivRetrieve`'s
     `tests/test_catalogue_origin_certification.py` and
     `RivRetrieve/verification-evidence`'s
     `tests/source/test_station_metadata_sources.py` (immediately deleting the
     six heavy ephemeral `verify.py` subdirectories afterward per workspace
     disk hygiene).
3. **Public handoff:** Only after both PRs are merged and verified on
   `RivRetrieve/verification-evidence` `main` and `RivRetrieve/RivRetrieve`
   `port/it-umbria`:
   - post a concise, safe public Step 2 handoff summary on
     [#1669](https://github.com/RivRetrieve/RivRetrieve/issues/1669) (keeping
     private originals and receipts out of public issues and this repository),
     close `#1669`, and confirm `#1602` remains open and `#870` stays `- [ ] 🚧`.

## Material unknowns carried forward (out of Step 2 scope)

- **Step 3 (`#1670`):** Formal admission of `AVGDAY`/`MINDAY`/`MAXDAY` series
  semantics, `ID_TIPOLOGIA_SENSORE` meanings, stage vertical reference/datum,
  daily boundary and time zone (`Europe/Rome` vs. `SOURCE_SILENT`), `NA`
  encoding, and any observation/series annotations.
- **Step 4 (`#1671`) & Step 5 (`#1672`):** `BulkStore` download URL policy,
  exact-duplicate deduplication vs. `SourceUnitCount` certification accounting,
  conflict-failure policy, calendar-year rollover handling, and upgrading
  `observations=CatalogueOnly()` to `observations=BulkStore(...)`.

Step 2 is complete when the Step 2 archive collections, declarations, bindings,
and extended `research/it-umbria-source-access.md` are merged on
`RivRetrieve/verification-evidence` `main`, the offline catalogue builder,
`CatalogueOnly` plugin, approved Format v4 packaged catalogue,
`docs/station-metadata.md` sync, and tests are merged and verified (including
controlled `verify.py` origin and station-metadata certification) on
`port/it-umbria`, and the safe public handoff summary is posted and `#1669` is
closed. Stop at the Step 2 handoff; do not begin Steps 3–7.
