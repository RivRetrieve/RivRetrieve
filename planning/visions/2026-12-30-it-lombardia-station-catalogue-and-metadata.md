# Italy (Lombardy) `it_lombardia` — Step 2: Station catalogue and metadata

- **Program:** [RivRetrieve/RivRetrieve#1305](https://github.com/RivRetrieve/RivRetrieve/issues/1305) (tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Effort issue:** [RivRetrieve/RivRetrieve#1694](https://github.com/RivRetrieve/RivRetrieve/issues/1694) (*Italy (Lombardy) port: 2. Station catalogue and metadata*)
- **Completion scope:** Verified completion of the Step 2 deliverables below completes Effort `#1694` (marking `#1694` closed only); publishing this vision alone does not. Program `#1305` remains open and `#870` remains `- [ ] 🚧` until Step 8 final review and merge to `main`.
- **Target branches:**
  - `RivRetrieve/RivRetrieve`: **`port/it-lombardia`** (never `main`; zero shared-engine edits). Currently at `2f230267d49b10f39467d2d31b14b5c0c72e50fd` (Step 1 vision PR `#1703`, Step 3 vision PR `#1739`, Step 3 series semantics PR `#1749`).
  - `RivRetrieve/verification-evidence`: **`main`**. Currently at `5458181fb01f3e0fcd3c85b736f66a3e2264e90e` (Step 1 PR `#320`, Step 3 PR `#328`).
- **Prior completed Efforts:**
  - Step 1 (`#1693`, closed): [planning/visions/2026-12-30-it-lombardia-source-scope-and-access.md](2026-12-30-it-lombardia-source-scope-and-access.md) (PR `#1703`), `RivRetrieve/verification-evidence#320` (`it_lombardia-access-2026-12-30-v1`, release `504303495`, `research/it-lombardia-source-access.md`).
  - Step 3 (`#1695`, closed): [planning/visions/2026-12-30-it-lombardia-series-identity-and-physical-meaning.md](2026-12-30-it-lombardia-series-identity-and-physical-meaning.md) (PR `#1739`), `RivRetrieve/verification-evidence#328` (`it_lombardia-series-2026-12-30-v1`, release `504515730`), PR `#1749` (`src/rivretrieve/_internal/providers/it_lombardia/__init__.py`, `series.py`, `tests/test_it_lombardia_series.py`).
- **Reference guides:** Follow [Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata), [Use a dedicated port branch](../../docs/maintenance/provider-ports.md#use-a-dedicated-port-branch), [Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine), and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

---

## 1. Objective and Why It Matters

Build the reproducible **Format v4 offline station catalogue**, private provenance and metadata declarations (`declarations/it_lombardia/catalogue.json` and `declarations/it_lombardia/station_metadata.json` in `RivRetrieve/verification-evidence`), and `CatalogueOnly()` `ProviderPlugin` for `it_lombardia` on `port/it-lombardia`, directly reusing the four-product `PhysicalFacts` and `SourceIdentity` contract landed in Step 3 (`src/rivretrieve/_internal/providers/it_lombardia/series.py`).

Once merged and certified, `it_lombardia` becomes discoverable offline through `rr.providers()`, `rr.products("it_lombardia")`, `sel = rr.find(provider="it_lombardia")`, `rr.as_frame(sel)`, `rr.series(sel)`, `rr.metadata(sel, extra=...)`, `rr.metadata_fields("it_lombardia")`, `rr.describe("it_lombardia")`, and `rr.provenance("it_lombardia")`—with honest availability, provenance-backed mixed-licence terms, curated station metadata, and an offline station-to-sensor crosswalk (`sensor_ids.json`) ready for Steps 4–5 (`#1696`/`#1697`)—while observation retrieval stays `CatalogueOnly()` until Step 5.

---

## 2. Empirical Facts Verified Against Retained Evidence (`2026-12-30`)

Reconciliation of retained Step 1 (`it_lombardia-access-2026-12-30-v1`) and Step 3 (`it_lombardia-series-2026-12-30-v1`) recordings established:

1. **Station cohort & sensor-to-station structure (`nf78-nj6b`, `1,462` total rows):**
   - `80` active (`storico='N'`) hydrometric stations (`idstazione`), each with strictly `1` active stage sensor (`Livello Idrometrico`, `80/80`) and at most `1` co-located active discharge sensor (`Portata fiume`, `35/80`, strict subset of the `80` stage stations).
   - Zero duplicate `nomestazione` values across the `80` active stations; zero station-level disagreements (`nomestazione`, `lat`, `lng`, `location`, `quota`, `provincia`, `cgb_est`, `cgb_nord`) between co-located stage and discharge rows. Only `idsensore`, `tipologia`, `unit_dimisura`, `datastart`, and `note` differ across co-located sensors.
   - `location` (Socrata `point` GeoJSON `[lng, lat]`) matches `lat`/`lng` with `0` mismatches across all `80` stations (`lat ∈ [44.990, 46.465]`, `lng ∈ [8.637, 11.290]`). `cgb_est`/`cgb_nord` (display-named `UTM_Est`/`UTM_Nord`) are redundant projected UTM Zone 32N coordinates (`~520k–612k E`).
   - Excluded per Step 1 (`#1693`): `6` zero-data `storico='S'` stage rows (`92`, `98`, `104`, `106`, `109`, `9086`) and `10` uncatalogued retired predecessor stage sensor IDs (`8113`, `8117`, `8142`, `8153`, `8177`, `8381`, `14021`, `14307`, `14313`, `14497`). Retained per Step 1: all `80` active stations including `~11–13` lake-level gauges and cross-border Po-basin stations.
2. **Exact empirical sensor membership across all 7 observation tables:**
   - `stage_validated` (`xubc-puka` `36` ∪ `gsyu-uxt3` `66` ∪ `3e8b-w7ay` `72`): **`72/80`** active stage sensors appear in the archive union (all `72` are in `3e8b-w7ay`; `0` appear in earlier archives without `3e8b-w7ay`). **`8`** active stage sensors (`1`, `3`, `6`, `15`, `16`, `8034`, `17448`, `19881`) have `0` rows across all three stage archives.
   - `stage_live` (`647i-nhxk`): **`80/80`** active stage sensors appear in `647i-nhxk`.
   - `discharge_validated` (`3iu8-z7xf` `16` ∪ `rdbp-83r6` `32` ∪ `ujnt-2rtf` `35`): **`35/35`** active discharge sensors appear in the archive union.
   - `discharge_live` (`647i-nhxk`): **`32/35`** active discharge sensors currently report in `647i-nhxk`; **`3`** active (`storico='N'`) discharge sensors (`10802` *Caslino d'Erba v. 4 novembre*, `22079` *Costa Masnaga Lambrugo*, `22528` *Cernobbio Ponte Nuovo* — all present in `ujnt-2rtf` through `2026-01-01`) currently have `0` rows in rolling `647i-nhxk`.
3. **Metadata and licence constraints:**
   - `nf78-nj6b.datastart` is proven inaccurate (`2026-01-01` for all `35` discharge sensors, `2025-01-01` for most stage sensors despite multi-decade records); `datastop` is always null on active rows.
   - `nf78-nj6b` publishes no `water_body_name` or `drainage_area_km2` columns. `view_nf78-nj6b.json` leaves `Quota`'s column description empty (`None`) and does not explicitly state a unit (`m` / `m s.l.m.`) or vertical datum.
   - `note` is non-empty on only `3` stage sensor rows (`3092`, `22029`, `3062`) and null on co-located discharge rows (`886`, `1364`).
   - Datasets carry mixed licences (`CC0 1.0` on `nf78-nj6b`, stage archives, and `647i-nhxk`; `IODL 2.0` on discharge archives `3iu8-z7xf`, `rdbp-83r6`, `ujnt-2rtf`), and `verified_source_terms` rejects two distinct `kind="license"` statements for one issuer.

---

## 3. Settled Design Decisions & Contracts

### 3.1 Station Cohort, Coordinates, and Offline Sensor Crosswalk

- **Stations (`80` rows in `stations.parquet`):** Keyed by `station_id = idstazione` (`String`), `latitude = float(lat)`, `longitude = float(lng)`, `crs = "EPSG:4326"` backed by an official retained `DocumentedValue("EPSG:4326")` evidence URL (official ARPA Lombardia station-registry documentation stating WGS84 coordinates and/or Socrata Point / GeoJSON specification retained during Step 2).
- **Offline sensor crosswalk (`sensor_ids.json`):** Package `sensor_ids.json` via `extra_packaged_files=("sensor_ids.json",)` (verified against `croissant.json` and readable via `load_verified_catalogue_json`, matching `it_arpae`'s `station_codes.json`) mapping every active `station_id` deterministically to its verified `stage` and optional `discharge` `idsensore` so Steps 4–5 resolve Socrata sensor IDs offline without live `nf78-nj6b` queries.

### 3.2 Station-Product Associations (`230` Rows) & Record Dates (`station_products.parquet`)

- **230 rows (`219` `available` + `11` `unknown`):**
  - `stage_validated` (`80` rows): `72` `availability="available"` (confirmed in `xubc-puka` ∪ `gsyu-uxt3` ∪ `3e8b-w7ay`) + `8` `availability="unknown"` (`1`, `3`, `6`, `15`, `16`, `8034`, `17448`, `19881`), each with a concise explicit `availability_reason` explaining absence from the retained historical stage archives while keeping active sensors queryable if future semiannual uploads include them.
  - `stage_live` (`80` rows): all `80` `availability="available"` (confirmed in `647i-nhxk`).
  - `discharge_validated` (`35` rows): all `35` `availability="available"` (confirmed in `3iu8-z7xf` ∪ `rdbp-83r6` ∪ `ujnt-2rtf`).
  - `discharge_live` (`35` rows): `32` `availability="available"` + `3` `availability="unknown"` (`10802`, `22079`, `22528`), each with an explicit `availability_reason` noting active `storico='N'` status with `0` rows in the retained rolling `647i-nhxk` snapshot.
  - *(If freshly captured Step 2 inventories reflect a legitimate upstream update under the same open terms, derive exact membership from the retained Step 2 snapshot and note any delta against `2026-12-30` in `research/it-lombardia-source-access.md`.)*
- **Record dates (`null` on all 4 products):** Keep `published_record_start_date = None` and `published_record_end_date = None` across all four products (`nf78-nj6b.datastart` is unreliable and observation-derived `min`/`max` are snapshot bounds rather than publisher-declared record bounds).

### 3.3 Curated Station Metadata (`station_metadata.parquet` & `declarations/it_lombardia/station_metadata.json`)

- **Core & curated extra columns:**
  - `nomestazione` (`String`, `80/80`) → `core_column="station_name"` (preserved verbatim in `extra=True`).
  - `provincia` (`String`, `80/80`, 2-letter Italian province code) → curated extra column (`core_column=None`).
  - `water_body_name` and `drainage_area_km2` remain absent (not published in `nf78-nj6b`).
  - **`quota` (`Float64`, `80/80`, numeric `10..2300`):** During Step 2 capture, check official ARPA Lombardia station-registry documentation for an explicit unit statement (`m` / `m s.l.m.`). Promote `quota` to `core_column="elevation_m"` (`source_unit="m"`, vertical datum `null`) **only** if backed by a retained official unit recording; otherwise expose `quota` verbatim as an extra-only column (`Float64`, `core_column=None`, `source_unit=None`, `description=None`) per the unknown-unit rule in `docs/maintenance/provider-ports.md`.
- **Withheld raw fields (each recorded with an explicit reason in `declarations/it_lombardia/station_metadata.json`):**
  - `idstazione`, `lat`, `lng` (core station keys and coordinates);
  - `location` (redundant GeoJSON Point duplicate of `lat`/`lng`);
  - `cgb_est`, `cgb_nord` (redundant projected UTM 32N coordinates);
  - `idsensore`, `tipologia`, `unit_dimisura`, `datastart`, `datastop`, `storico` (sensor-level, inaccurate `datastart`, null `datastop`, or constant `"N"` — with `idsensore` packaged in `sensor_ids.json`);
  - `:@computed_region_af5v_nc64`, `:@computed_region_ttgh_9sm5` (Socrata internal auto-generated polygon surrogate keys);
  - `note` (free-text sensor-level notes present on only `3` stage rows `3092`/`22029`/`3062` and absent on co-located discharge rows — preserved in `research/it-lombardia-source-access.md` and Step 7 user docs rather than `station_metadata.parquet`).

### 3.4 Mixed `CC0 1.0` + `IODL 2.0` Terms & `CatalogueOnly()` Plugin

- **Multi-licence terms (`de_niwis` pattern):** Bind verbatim `verified_public_recording` excerpts for `CC0 1.0` (`view_nf78-nj6b.json` / `cc0_1_0_legalcode.html`), `IODL 2.0` (`view_3iu8-z7xf.json` / `iodl_2_0.html`), and Regione Lombardia's portal per-dataset licence clause (`portal_note_legali.html`, matching exact raw bytes) as **`kind="terms"`** (`forbidden_statement_kinds=("license", "citation")`), leaving `provider.license = None` and `provider.citation = None` in `provider.json`. Document both licences and ARPA Lombardia attribution clearly in `STATION_METADATA_NOTICE` and Step 7 user docs.
- **`ProviderPlugin` (`src/rivretrieve/_internal/providers/it_lombardia/plugin.py`):**
  - `provider_id = ProviderId("it_lombardia")`, `countries = ("ITA",)`, `catalogue = Path(__file__).with_name("catalogue")`, `observations = CatalogueOnly()`.
  - `required_credentials = ()`, `optional_credentials = ("IT_LOMBARDIA_APP_TOKEN",)`, `credential_headers = (CredentialHeaderBinding("IT_LOMBARDIA_APP_TOKEN", "X-App-Token", ("https://www.dati.lombardia.it",)),)`, `service_policies = ()` (until Step 4–5 switches `observations` to `LiveStages`).
- **Reuse of Step 3 `series.py` and lazy `__init__.py`:** Keep `src/rivretrieve/_internal/providers/it_lombardia/__init__.py` docstring-only (removing its Step 3 `from .series import PROVIDER_ID` eager import, matching `de_niwis/__init__.py` and `it_arpae/__init__.py`) so `plugin.py` owns `PROVIDER_ID` without tripping `test_provider_plugin_contract.py`'s lazy-discovery guard or creating a circular import when `series.py` imports `PROVIDER_ID` from `.plugin`. Import `PRODUCT_IDS`, `product_facts`, and `source_descriptions` from `it_lombardia/series.py`, aligning `series.py`'s `catalogue:it_lombardia:source.*` evidence handles to the exact source fact names bound in `origins.py` while keeping all `PhysicalFacts` values intact.

---

## 4. Deliverables & Sequencing

### Phase A — `RivRetrieve/verification-evidence` (PR to `main`, independently reviewed & merged first)

1. **Retain and verify Step 2 catalogue evidence bundle:** Ensure all catalogue-build inputs (including `nf78-nj6b`, `/api/views/*.json`, `cc0_1_0_legalcode.html`, `iodl_2_0.html`, `portal_note_legali.html`, the 6 historical `inv_*.json` + 2 live sensor-count inventories, official `EPSG:4326`/`WGS84` CRS documentation, official `Quota` unit documentation if available, and the derived `official/native.parquet` + `selection.json`) are retained in a manifest-bound collection (registered in `inventory/collections.json`, validated with `archive validate` and independent `archive fetch` SHA-256 parity, deleting temporary staging dirs afterward).
2. **Author private declarations:**
   - `declarations/it_lombardia/catalogue.json` (selection, acquisitions, verbatim `kind="terms"` statements, fact bindings, and `native_revision`).
   - `declarations/it_lombardia/station_metadata.json` (all exposed and withheld `nf78-nj6b` fields with explicit reasons and limitations).
3. **Extend `research/it-lombardia-source-access.md`:** Append a Step 2 section documenting the `nf78-nj6b` field audit, station-product availability matrix (`219` `available` + `11` `unknown`), `CRS` and `Quota` documentation outcome, `de_niwis`-style mixed-terms binding, and catalogue build/certification summary.
4. **Verify & merge:** Pass `archive validate`, `pytest -q`, CI checks, and independent review; merge into `main`.

### Phase B — `RivRetrieve/RivRetrieve` (PR to `port/it-lombardia`, never `main`, independently reviewed)

1. **Provider catalogue modules under `src/rivretrieve/_internal/providers/it_lombardia/`:**
   - `plugin.py` (`CatalogueOnly()`, credentials/headers, `countries=("ITA",)`).
   - `origins.py` (`STATION_CATALOGUE_ORIGINS`, `STATION_METADATA_FIELDS`, `STATION_METADATA_NOTICE`, `SelectedAcquisitionProvenanceSpec` with `kind="terms"` & `forbidden_statement_kinds=("license", "citation")`, `build_acquisition_provenance`, `CATALOGUE_BUILD_DECLARATIONS`).
   - `generate_catalogue.py` and `catalogue_build.py` (`CATALOGUE_PLUGIN` using `CatalogueBuildPlugin` convention defaults, `native_only` / `prepare_inputs` / `build`, emitting `sensor_ids.json` as `extra_packaged_files`).
   - Remove `from .series import PROVIDER_ID` from `src/rivretrieve/_internal/providers/it_lombardia/__init__.py` (docstring-only so discovery never eagerly imports `series.py` and `series.py` can import `PROVIDER_ID` from `.plugin` cleanly), and align `series.py`'s `catalogue:it_lombardia:source.*` evidence handles to `origins.py`'s declared source fact names (preserving all Step 3 `PhysicalFacts`, schemas, and parsing behavior).
   - Generate and commit Format v4 packaged artifacts under `src/rivretrieve/_internal/providers/it_lombardia/catalogue/` (`format.json`, `products.parquet`, `stations.parquet`, `station_products.parquet`, `source_series.parquet`, `physical_facts.parquet`, `series_claims.parquet`, `station_metadata.parquet`, `metadata_fields.json`, `provider.json`, `provenance.json`, `provenance_*.parquet`, `croissant.json`, `sensor_ids.json`).
2. **Offline tests (`tests/test_it_lombardia_catalogue.py` and built-in roster test maps):**
   - Add `tests/test_it_lombardia_catalogue.py` verifying deterministic catalogue build from synthetic/fixture inputs, `80` stations, `230` station-products (`219` `available` + `11` `unknown` with reasons, `null` record dates), `sensor_ids.json` croissant-verified round-trip, `station_metadata` core & extra columns (including `quota` outcome), `provider.json` (`license=None`, `citation=None`), and offline discovery APIs (`rr.providers()`, `rr.products("it_lombardia")`, `sel = rr.find(provider="it_lombardia")`, `rr.as_frame(sel)`, `rr.series(sel)`, `rr.metadata(sel, extra=...)`, `rr.metadata_fields("it_lombardia")`, `rr.describe("it_lombardia")`, `rr.provenance("it_lombardia")`).
   - Update the existing `BUILTIN_PROVIDER_IDS` test maps (`tests/test_package.py` and `tests/test_station_metadata_areas.py`) for newly discovered `it_lombardia` (permitted under `provider-ports.md`'s test-update boundary; zero edits under `src/rivretrieve/` outside `it_lombardia/`).
3. **Verification:**
   - Pass `ruff format --check`, `ruff check`, `ty check src/rivretrieve/_internal/providers/it_lombardia`.
   - Pass offline `pytest --logic-only` across `tests/test_it_lombardia_series.py`, `tests/test_it_lombardia_catalogue.py`, `tests/test_provider_architecture_contracts.py`, `tests/test_provider_plugin_contract.py`, `tests/test_station_metadata*.py`, `tests/test_package.py`, and origin certification (`verify.py` / `test_catalogue_origin_certification.py` against the merged private declarations, cleaning up heavy `verify.py` scratch subdirectories immediately afterward per workspace hygiene rules).
   - Pass independent review and merge into `port/it-lombardia`.
4. **Public handoff:** After both Phase A (`verification-evidence` `main`) and Phase B (`RivRetrieve` `port/it-lombardia`) are merged and verified on target branches, post a concise safe public summary on `#1694` with PR links and close `#1694` only. Confirm `#1305` remains open and `#870` remains `- [ ] 🚧`.

---

## 5. Scope Boundaries, Exclusions & Remaining Open Details

- **Explicit exclusions (deferred to Steps 4–8):**
  - No `fetch.py`, `parse.py`, `config.py`, `LiveStages`, SoQL request planner, or `PublisherServicePolicy` (Steps 4–5 `#1696`/`#1697`).
  - No shared-engine edits outside `src/rivretrieve/_internal/providers/it_lombardia/`.
  - No user-facing docs (`README.md`, `docs/providers/`) (Step 7 `#1699`).
- **Open to Step 2 implementation:**
  - Exact official retained URL proving `EPSG:4326`/`WGS84` CRS and whether official ARPA Lombardia documentation explicitly confirms `Quota` in metres (promoting `quota` → `elevation_m`) or leaves it extra-only (`core_column=None`).
  - Exact evidence-collection packaging layout (`it_lombardia-catalogue-2026-12-30-v1` bundling/reusing Step 1+3 inputs plus any new CRS/Quota recording and `official/native.parquet`) and exact `origins.py` / `series.py` fact-name alignment.
