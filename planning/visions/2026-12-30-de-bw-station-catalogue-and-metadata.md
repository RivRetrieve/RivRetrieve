# Germany (Baden-Württemberg): LUBW UDO 4.0 (`de_bw`) — station catalogue and metadata

Establish Step 2 of the `de_bw` provider port: derive and publish the
deterministic `native.parquet` collection from the already-retained Step 1
originals in `RivRetrieve/verification-evidence` (with **zero new live HTTP
captures**), author the Format v4 station-metadata review declaration
(`declarations/de_bw/station_metadata.json`), catalogue selection declaration
(`declarations/de_bw/catalogue.json`), and archive test bindings, extend
`research/de-bw-source-access.md`, and land a reproducible strictly offline
**Format v4** catalogue builder (`catalogue_build.py`, `origins.py`,
`generate_catalogue.py`), `CatalogueOnly` `ProviderPlugin` registration
(`plugin.py`), approved packaged catalogue artifacts, `docs/station-metadata.md`
sync, and public/private verification on `port/de-bw`.

Verified completion of the Step 2 work below completes
[#1686](https://github.com/RivRetrieve/RivRetrieve/issues/1686), Step 2 of
[Program #884](https://github.com/RivRetrieve/RivRetrieve/issues/884) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed [Step 1 vision](2026-12-30-de-bw-source-scope-and-access.md)
([#1685](https://github.com/RivRetrieve/RivRetrieve/issues/1685), PR `#1701`).

In `RivRetrieve/RivRetrieve`, target `port/de-bw` as the base branch for all
PRs in Steps 1–7 (**never `main`**), and keep all provider code strictly inside
`src/rivretrieve/_internal/providers/de_bw/`, tests (including all-provider test
registry entries), and generated reference docs (`docs/station-metadata.md`,
`docs/_generated/reference-tables.md`) — **zero shared-engine edits on
`port/de-bw`**. Built-in providers and offline catalogue builders are discovered
automatically from `plugin.py` (`PLUGIN = ProviderPlugin(...)`) and
`catalogue_build.py` (`CATALOGUE_PLUGIN = CatalogueBuildPlugin(...)`) without
editing central manifest or certification lists. In
`RivRetrieve/verification-evidence`, target `main` and follow `docs/intake.md`
and `docs/station-metadata-review.md`.

## Inputs and strictly offline reproducibility

Build the canonical catalogue strictly offline from verified retained originals
only, with **zero live HTTP calls** during `generate_catalogue.py` /
`catalogue_build.py` execution (reading verified inputs through
`RetainedInputReceipt`) and **zero new live captures** from LUBW in Step 2:

1. **Reuse verified Step 1 originals (`de_bw-access-2026-12-30-v1`):**
   - Merged on `RivRetrieve/verification-evidence` `main` in
     `RivRetrieve/verification-evidence#315`
     (`6f5efce63199661189b5401f01ee4e51e5992c49`, release `504050491`, manifest
     SHA-256
     `a30fadf94fa86c4bebe120aee5a35442d3c688f269a68231801f8d767f2537b3`):
     - `de-bw-udo-landespegel-kml` (`web/de-bw-udo-landespegel-kml.body`,
       `127,853 B`): UTF-8 KML export of UDO 4.0 `dataViews/w7_ncwujdpwwWUpfLHym`
       with `258` Placemarks, `SimpleData` fields `Messstellennummer`,
       `Station`, and `Gewässer`, and server-reprojected `EPSG:4326`
       `<coordinates>` (`256/258` valid Baden-Württemberg coordinates, `2/258`
       `(0.0, 90.0)` North Pole placeholders);
     - `de-bw-udo-d-messstelle-tabledata`
       (`web/de-bw-udo-d-messstelle-tabledata.body`, `35,340 B`): UDO 4.0
       `D Messstelle` JSON (`rowsTotal: 258`, exact 1:1 `Messstellennummer`
       corroboration with KML);
     - `de-bw-export-tagesaktuelle-all-q` (`5,668,099 B`, `241` stations) and
       `de-bw-export-tagesaktuelle-all-w` (`5,937,933 B`, `252` stations):
       unfiltered rolling 5-day 15-min coverage snapshots establishing empirical
       per-station `15min_discharge` and `15min_stage` availability;
     - `de-bw-terms-uis-nutzungsvereinbarung` (`52,602 B`),
       `de-bw-rips-meta-pegel-html` (`89,633 B`), and
       `de-bw-rips-meta-pegel-csw-xml` (`15,887 B`, `dateStamp: 2026-12-28`):
       verbatim original-language German `UIS-Nutzungsvereinbarung` terms and
       mandatory attribution recordings;
     - `de-bw-udo-landespegel-workbook-html` (`1,057,465 B`): UDO 4.0 workbook
       embedding the `Daten für Datenschnittstellen` export targets and API
       documentation texts.
2. **Build and publish deterministic `native.parquet`
   (`de_bw-catalogue-native-2026-12-30-v1` or dated equivalent):**
   - Run the offline `--native-only` handoff from the verified retained Step 1
     originals to materialize the deterministic `native.parquet` table, package
     and publish it as a derived collection (`role="derived_input"` with
     explicit `derived_from` / lineage to `de_bw-access-2026-12-30-v1`) in
     `RivRetrieve/verification-evidence`, and verify via `archive validate` and
     independent `archive fetch` SHA-256 byte parity (immediately deleting
     temporary local staging directories afterward).

## Settled station universe and exclusions

Reconcile UDO 4.0 KML (`258` Placemarks) with `D Messstelle` (`258` rows; exact
1:1 `Messstellennummer` match; KML `Station` avoids the double-space formatting
glitches on `2301` *Riegel-Pumpwerksteg* and `47540` *Stefansweiler Mühle* in
`D Messstelle`):

- **Excluded (`3` standing-water Lake Constance / `Bodensee` lake-level gauges):**
  - `906` *Konstanz* (`Bodensee` — stage-only, `0` daily or 15-min `Q`; also in
    `de_pegelonline` at `0 m`),
  - `913` *Friedrichshafen* (`Bodensee` — stage-only, `0` daily or 15-min `Q`),
  - `76171` *Radolfzell* (`Bodensee (Untersee)` — stage-only, `0` daily or
    15-min `Q`).
- **Retained (`255` flowing surface-water *Landespegel*):**
  - Keyed by LUBW's official `Messstellennummer` as decimal string (e.g.,
    `"105"`, `"76167"`, matching `CAMELS-DE` `DE1*`; never mixed with HVZ/NIZ
    5-digit `DASA` IDs).
  - Includes all **`8` `(Add.)` *Landespegel Spezial* summed gauges** verbatim
    (`1159` *Mengen (Add.)*, `1173` *Hermentingen (Add.)*, `3310` *Wahlwies
    (Add.)*, `3339` *Riegel (Add.)*, `60681` *Grünsfeld (Add.)*, `61183`
    *Donaueschingen (Add.)*, `76167` *Bleibach-WKA (Add.)*, `76273` *Blaubeuren
    (Add.)* — all 8 verified to carry multi-decade daily `Q` on
    `landespegel-bw-tagesmittelwert`), karst-spring outflow gauges (`Blautopf`,
    `Gallusquelle`, `Bronnbachquelle`), flowing channel gauges (`Achkanal`,
    `Leopoldskanal`), and flowing river stage-only gauge `61307` (*Weinheim /
    Weschnitz*).
  - Border-gauge overlap verified on `main` (`ca52cfcf`): `0` stations within
    `500 m` of `de_rlp` or `de_bayern`; among the `255` retained gauges, `3329`
    *Konstanz* (Rhein) co-locates with `de_pegelonline` (`KONSTANZ-RHEIN`) and
    `57127` *Besigheim* is `335 m` from WSV `BESIGHEIM WEHR UP`, while `26`
    gauges overlap with `de_niwis` (`1991–present` subset); retain all `255`
    state gauges and document the overlap transparently.

## Coordinates, Format v4 station metadata, products, and terms

- **Coordinates and CRS (zero `pyproj` dependency):**
  - **`253/255`** kept stations use UDO 4.0 KML's server-reprojected
    `EPSG:4326` `<coordinates>` (`lon 7.574234°–10.361720°E`,
    `lat 47.581351°–49.625873°N`).
  - **`2/255`** active stations — `1118` (*Königsbronn*, *Leerausbach*) and
    `1462` (*Wendlingen-Kläranlage*, *Neckar*) — carry literal placeholder North
    Pole coordinates `(0.0, 90.0)` in UDO 4.0 KML (while both actively report
    `Q` and `W` on `tagesaktuelle-werte`). Retain both stations; during offline
    `--native-only` materialization into `native.parquet`, null the `(0.0, 90.0)`
    placeholder pair to `latitude=None`, `longitude=None` so `origins.py` maps
    `latitude` / `longitude` directly and derives `crs="unknown"` via shared
    `ConstantCrsConversion(..., coordinate_columns=(NativeColumn("longitude"),
    NativeColumn("latitude")), crs="EPSG:4326", on_missing="unknown",
    require_complete_pair=True)` (matching `de_pegelonline`'s mixed `EPSG:4326`
    / `unknown` pattern; never emit `(0.0, 90.0)` as real WGS84 coordinates and
    never import third-party or NIWIS coordinates).
- **Format v4 station metadata (`STATION_METADATA_FIELDS` in `origins.py` +
  `declarations/de_bw/station_metadata.json`):**
  - Declare the two verified core columns directly in `origins.py` (omitting a
    pass-through `station_metadata.py` wrapper):
    - `Station` (`String`, `core_column="station_name"`, `255/255`, sourced
      verbatim from UDO 4.0 KML `SimpleData[@name="Station"]`);
    - `Gewässer` (`String`, `core_column="water_body_name"`, `255/255`, sourced
      verbatim from UDO 4.0 KML `SimpleData[@name="Gewässer"]`).
  - **Zero `extra=True` columns:** UDO 4.0's `D Messstelle` and KML publish no
    other station attributes. Do not invent synthetic metadata columns (for
    example, `(Add.)` is already preserved verbatim inside `Station`).
  - **Absent core concepts (document in `limitations` in
    `declarations/de_bw/station_metadata.json`, never in `withheld_fields`):**
    `drainage_area_km2`, `elevation_m`, and `elevation_datum` are not published
    in UDO 4.0 (and RIPS-GDI publishes no `Pegel` layer; HVZ/NIZ are excluded
    under restrictive `Impressum` copyright terms).
  - **Explicitly `withheld_fields` (recorded with reasons in
    `declarations/de_bw/station_metadata.json`):** `Messstellennummer`
    (redundant with `station_id`), `D Messstelle` composite display label column
    (redundant concatenation of `Station`, `Messstellennummer`, and `Gewässer`
    with double-space formatting on `2301` and `47540`), and HVZ/NIZ portal
    station fields (`catchmentArea`/`EZG`, `zeroPoint`/`PNP`, `operator`,
    `DASA` ID — withheld due to restrictive HVZ/NIZ `Impressum` terms without
    UIS open-data linkage).
- **Catalogue products (`4`) and `station_products.parquet` (`1,020` rows):**
  - Declare `4` products matching Step 1's two stateless UDO 4.0 `EXPORTVIEWS`
    routes × two quantities:
    - `daily_discharge` (`landespegel-bw-tagesmittelwert`, `parameter-id=1`,
      `observed_property="discharge"`, native `source_unit="m³/s"` → canonical
      unit `"m3/s"`),
    - `daily_stage` (`landespegel-bw-tagesmittelwert`, `parameter-id=2`,
      `observed_property="stage"`, native `source_unit="cm"` → canonical unit
      `"m"`),
    - `15min_discharge` (`landespegel-bw-tagesaktuelle-werte`, `parameter-id=1`,
      `observed_property="discharge"`, native `source_unit="m³/s"` → canonical
      unit `"m3/s"`),
    - `15min_stage` (`landespegel-bw-tagesaktuelle-werte`, `parameter-id=2`,
      `observed_property="stage"`, native `source_unit="cm"` → canonical unit
      `"m"`).
  - Populate `quantity` and `source_unit` (witnessed in Step 1 `EXPORTVIEWS`
    responses) in Step 2 `PhysicalFacts`, while keeping unestablished Step 3
    `PhysicalFacts` fields (`frequency`, `statistic`, `temporal_support`,
    `timestamp_anchor`, `time_zone`, `vertical_reference`, `vertical_datum`,
    `day_definition`) and the corresponding `products.parquet` columns
    (`frequency`, `statistic`, `period_type`, `period_anchor`) honestly
    conservative (`NOT_ESTABLISHED` / `"unknown"`), supplying
    `BuiltCatalogue.source_descriptions` directly in Step 2 (without premature
    `config.py`) and updating them in Step 3 (`#1687`).
  - Populate `station_products.parquet` (`255 × 4 = 1,020` rows) honestly:
    - `daily_discharge` and `daily_stage`: `availability="unknown"` across all
      `255` kept stations with a clear `availability_reason` explaining that
      LUBW publishes no station-parameter availability index for
      `landespegel-bw-tagesmittelwert` (and Step 2 probes proved daily `Q`/`W`
      cannot be inferred from rolling 5-day 15-min snapshots; `rr.find(...)`
      selects both `"available"` and `"unknown"` rows without pre-excluding
      stations).
    - `15min_discharge`: `availability="available"` on the **`241`** kept
      stations witnessed in Step 1 `de-bw-export-tagesaktuelle-all-q`, and
      `availability="unknown"` on the remaining **`14`** stations absent from
      that 5-day rolling snapshot.
    - `15min_stage`: `availability="available"` on the **`249`** kept stations
      witnessed in Step 1 `de-bw-export-tagesaktuelle-all-w` (`252` total minus
      the `3` excluded `Bodensee` gauges), and `availability="unknown"` on the
      remaining **`6`** stations (`1159`, `3310`, `3339`, `60681`, `76167`,
      `76273`) absent from that 5-day rolling snapshot.
- **Provider terms and attribution (`provider.json` & `STATION_METADATA_NOTICE`):**
  - Leave `provider.json["license"] = None` (LUBW states custom permissive terms
    with no short SPDX/standard licence identifier), and set
    `provider.json["citation"]` verbatim to the German `kind="citation"`
    `SourceStatement` so `(provider.json["license"], provider.json["citation"])`
    matches `verified_catalogue_terms` identically.
  - Record verbatim German `kind="terms"` and `kind="citation"`
    `SourceStatement` entries verified byte-exact against retained Step 1
    `web/de-bw-terms-uis-nutzungsvereinbarung.body` and
    `web/de-bw-rips-meta-pegel-csw-xml.body` (preserving LUBW's exact mixed
    quotation characters `„...Württemberg".` verbatim from the retained HTML so
    automatic `verified_public_recording` `exact_text` parity passes).
  - `STATION_METADATA_NOTICE` identifies LUBW Abt. 4 – Wasser (*Pegel- und
    Datendienst*) and the four Regierungspräsidien, the `255`-station flowing
    *Landespegel* universe (excluding the `3` standing-water `Bodensee` gauges),
    the `253` `EPSG:4326` + `2` `crs="unknown"` placeholder coordinate handling
    (`1118`, `1462`), the `26`-gauge `de_niwis` overlap, and absent
    `drainage_area_km2` / `elevation_m`.

## Step 2 deliverables and evidence of success

1. **Private archive evidence, declarations, and research record
   (`RivRetrieve/verification-evidence`, PR targeting `main`, independently
   reviewed):**
   - Run the offline `--native-only` handoff against `de_bw-access-2026-12-30-v1`
     to materialize deterministic `native.parquet`, package and publish it as a
     manifest-bound collection (e.g., `de_bw-catalogue-native-2026-12-30-v1`) in
     `inventory/collections.json`, verify `archive validate` and independent
     `archive fetch` SHA-256 byte parity, and immediately delete temporary local
     staging directories.
   - Author `declarations/de_bw/catalogue.json` and
     `declarations/de_bw/station_metadata.json` (`schema_version: 1`, strictly
     conforming to `docs/station-metadata-review.md`), and wire
     `archive/test_bindings.py` (including `DeclarationBinding` for
     `maintenance/catalogue/de_bw/station_metadata.json` and
     `maintenance/catalogue/de_bw/official/selection.json`) and any required
     cohort wiring in `verify.py` so controlled `verify.py` executes both
     `RivRetrieve/RivRetrieve`'s `tests/test_catalogue_origin_certification.py`
     and `RivRetrieve/verification-evidence`'s
     `tests/source/test_station_metadata_sources.py` for `de_bw`.
   - Extend `research/de-bw-source-access.md` with the Step 2 station-by-station
     reconciliation (`258` → `255` kept vs. `3` `Bodensee` excluded), the `2`
     `(0.0, 90.0)` placeholder coordinate handling (`1118`, `1462`), the
     22-station daily `tagesmittelwert` availability probe findings, German
     provider proximity results (`de_rlp`, `de_bayern`, `de_pegelonline`,
     `de_niwis`), metadata curation rationale, and Step 3–4 unknowns.
   - Pass `uv run --isolated --frozen python -B -m archive validate --catalogue inventory/collections.json`
     and `uv run --isolated --frozen python -B -m pytest -q`.
2. **Public catalogue builder, `CatalogueOnly` plugin, packaged artifacts, and
   verification (`RivRetrieve/RivRetrieve`, PR targeting `port/de-bw`,
   independently reviewed):**
   - Implement strictly inside `src/rivretrieve/_internal/providers/de_bw/`:
     `__init__.py`, `plugin.py` (`PLUGIN = ProviderPlugin(provider_id="de_bw", countries=("DEU",), catalogue=..., observations=CatalogueOnly(), ...)`),
     `catalogue_build.py` (`CATALOGUE_PLUGIN = CatalogueBuildPlugin(...)`),
     `origins.py`, `generate_catalogue.py`, and approved packaged Format v4
     `catalogue/*` artifacts (zero shared-engine edits; omit premature
     `config.py` / `fetch.py` / `parse.py` in Step 2).
   - Sync generated reference docs:
     - `docs/station-metadata.md` via
       `uv run python docs/scripts/metadata_fields.py --write` (and verify
       `--check`);
     - `docs/_generated/reference-tables.md` via
       `uv run python scripts/generate_reference.py`.
   - Add focused offline/synthetic tests reusing `tests/_synthetic/`
     (`RetainedArchiveBuilder`) covering station filtering (`255` kept, `3`
     `Bodensee` excluded, `8` `(Add.)` retained verbatim), placeholder
     `(0.0, 90.0)` → `crs="unknown"` / `None` coordinates on `1118` and `1462`,
     clean KML `Station` names on `2301` and `47540`, `station_products`
     availability counts (`255` `unknown` each for daily `Q`/`W`; `241`
     `available` / `14` `unknown` for 15-min `Q`; `249` `available` / `6`
     `unknown` for 15-min `W`), catalogue discovery (`rr.find(provider="de_bw", ...)`),
     and `rr.metadata_fields("de_bw")`, and update existing all-provider test
     registries and `43` → `44` provider-count assertions for `de_bw` across:
     `tests/test_package.py`, `tests/test_station_metadata_areas.py`,
     `tests/test_catalogue_evidence.py` (both v2-legacy exclusion sets),
     `tests/test_catalogue_origin_certification.py` (`_expected_declarations()`
     and `_assert_reviewed_crs()`), `tests/test_catalogue_lazy_pushdown.py`,
     `tests/test_frequency.py`, and `tests/test_provider_service_policies.py`.
   - Verify passing `tests/test_catalogue_lazy_pushdown.py`,
     `tests/test_provider_architecture_contracts.py`, `tests/test_package.py`,
     `tests/test_station_metadata_areas.py`, `tests/test_catalogue_evidence.py`,
     `tests/test_documentation.py::test_generated_reference_is_current`, and
     the full `uv run pytest --logic-only` suite excluding only the three
     pre-Step-5/7 doc-policy assertions that require `service_policies` and
     `docs/providers/<provider>.md` for every `BUILTIN_PROVIDER_IDS` entry
     without exempting `CatalogueOnly()`
     (`test_provider_pages_document_request_policy_consistently`,
     `test_service_policies_generator_surfaces_all_services_bounds_and_drift`,
     and `test_request_policies_page_renders_all_services` — do not pull Step 5
     `service_policies` or Step 7 user docs into Step 2, and do not weaken
     `tests/test_documentation.py` or `tests/test_reference_contracts.py` on
     `port/de-bw`).
   - Run controlled `verify.py` acceptance against the reviewed
     `verification-evidence` and `port/de-bw` revisions covering
     `RivRetrieve/RivRetrieve`'s `tests/test_catalogue_origin_certification.py`
     and `RivRetrieve/verification-evidence`'s
     `tests/source/test_station_metadata_sources.py` (immediately deleting the
     six heavy ephemeral `verify.py` subdirectories afterward per workspace disk
     hygiene).
3. **Public handoff:** Only after both PRs are merged and verified on
   `RivRetrieve/verification-evidence` `main` and `RivRetrieve/RivRetrieve`
   `port/de-bw`:
   - post a concise, safe public Step 2 handoff summary on
     [#1686](https://github.com/RivRetrieve/RivRetrieve/issues/1686) (keeping
     private originals and receipts out of public issues and this repository),
     close `#1686`, and confirm `#884` remains open and `#870` stays `- [ ] 🚧`.

## Material unknowns carried forward (out of Step 2 scope)

- **Step 3 (`#1687`):** Formal admission of `PhysicalFacts`, `SourceIdentity` /
  `SeriesMapping`, `MEZ` (`UTC+01:00`) / `label_time` / `day_definition`
  verification across multiple stations (including DST behavior for 15-min),
  German decimal-comma / leading-whitespace / thousands-separator / `-999`
  sentinel vs valid negative stage parsing rules, raw-data status, and any
  `AnnotationSchema` (including whether `(Add.)` summed gauges warrant a series
  annotation).
- **Step 4 (`#1688`) & Step 5 (`#1689`):** `SourceRequestPlanner` windowing
  (unwindowed daily mean vs rolling 5-day 15-min), disambiguation of identical
  `HTTP 200` `"values": []` responses on unmeasured series vs unknown station
  IDs, live pacing checks, and upgrading `observations=CatalogueOnly()` to
  `observations=LiveStages(...)`.

Step 2 is complete when the derived `native.parquet` collection, declarations,
bindings, and extended `research/de-bw-source-access.md` are merged on
`RivRetrieve/verification-evidence` `main`, the offline catalogue builder,
`CatalogueOnly` plugin, approved Format v4 packaged catalogue,
`docs/station-metadata.md` sync, and tests are merged and verified (including
controlled `verify.py` origin and station-metadata certification) on
`port/de-bw`, and the safe public handoff summary is posted and `#1686` is
closed. Stop at the Step 2 handoff; do not begin Steps 3–7.
