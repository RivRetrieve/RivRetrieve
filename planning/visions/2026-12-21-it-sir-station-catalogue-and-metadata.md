# Italy (Tuscany): Regione Toscana SIR (`it_sir`) — station catalogue and metadata

Establish Step 2 of the `it_sir` provider port: capture the bounded Step 2
metadata-only station-product census, edge-case witnesses, and deterministically
derived `native.parquet` in `RivRetrieve/verification-evidence`, author the v4
station-metadata review declaration (`declarations/it_sir/station_metadata.json`),
catalogue declaration (`declarations/it_sir/catalogue.json`), archive bindings,
`verify.py` cohort wiring, and private source-certification tests, extend
`research/it-sir-source-access.md`, and land a reproducible offline **Format v4**
catalogue builder (`origins.py`, `generate_catalogue.py`), approved packaged
catalogue artifacts, `CatalogueOnly` registration, origin-gate enrollment,
`docs/station-metadata.md` sync, and public/private verification on
`port/it-sir`.

Verified completion of the Step 2 work below completes
[#1515](https://github.com/RivRetrieve/RivRetrieve/issues/1515), Step 2 of
[Program #361](https://github.com/RivRetrieve/RivRetrieve/issues/361) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed [Step 1 vision](2026-12-21-it-sir-source-scope-and-access.md)
([#1514](https://github.com/RivRetrieve/RivRetrieve/issues/1514)).

In `RivRetrieve/RivRetrieve`, target `port/it-sir` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's own `main` branch and archive-intake conventions
(including `docs/station-metadata-review.md`). Treat earlier exploratory notes
in `#361` and legacy PR #102 strictly as leads; rely only on verified retained
originals.

## Inputs, captures, and offline reproducibility

Build the canonical catalogue strictly offline from verified retained originals
only, with **zero live HTTP calls** during `generate_catalogue.py` execution
and **zero mass-downloading** of SIR archive CSVs:

1. **Reuse verified Step 1 evidence (`it_sir-access-2026-12-21-v1`):**
   - Registered on `RivRetrieve/verification-evidence` `main` in
     `RivRetrieve/verification-evidence#284` (`fca9f09e`, release `491730586`,
     manifest SHA-256
     `18ae3b1bd15defabeb010faa99227d40ce281cffdfa3ab338a94b737d603dc4b`):
     - `it-sir-ajax-idro-all` (`304` `TOS*` features, raw Latin-1 bytes),
       `it-sir-ajax-idro-sir` (`223` `Automatiche SIR` [`REG-TOS`] features),
       and `it-sir-ajax-idro-trad` (`40` `Tradizionali` [`39 REG-TOS` +
       `1 SIM-PI`] features, raw Latin-1 bytes);
     - `it-sir-wfs-cf-idrometri` (`204` active features in `EPSG:3003`) and
       `it-sir-wfs-cf-bacini-sottesi-2022` (`162` sub-catchment polygons with
       `id_stazion` and `sup_kmq`);
     - `it-sir-terms-licenze` (`terms/licenze.html`, verbatim Italian
       `CC BY-SA 4.0` licence, permissions/conditions, and attribution example,
       SHA-256 `1d8093ac65ef79fd4ff2b0c24509e5d586d962725102457051d4bdc8d8da02a7`);
     - Step 1 genuine observation CSV witnesses (`TOS01004005` `idro_l` and
       `idro_p`, `TOS10004860` `idro_p` and `idro_l`, `TOS02004011` `idro_h12`).
2. **Capture and archive a bounded Step 2 supplemental support collection:**
   - Capture politely (anonymous, `User-Agent: RivRetrieve`, serial,
     `>= 1.25 s` minimum interval) into a private collection (e.g.,
     `it_sir-catalogue-<date>-v1`, validated per the `verification-evidence`
     README via `archive validate` and independent `archive fetch` byte-parity
     check to a fresh directory outside source checkouts) with paired raw
     bodies and HTTP receipts (stripped of session cookies) covering:
     - **Metadata-only station-product census across the `223` kept `hysto=1`
       river stations** (zero CSV mass-downloads):
       - `GET https://www.sir.toscana.it/archivio/stazione_full.php?IDS={station}`
         (~`102 B` HTML returning the station's primary `getDataDetail('<idst>', ...)`
         product code);
       - `GET https://www.sir.toscana.it/archivio/dati.php?LEGEND=1&IDST={primary}&IDS={station}`
         (~`1–2 KB` HTML listing the primary product title plus all
         `Prodotti correlati` `getDataDetail('<idst>', ...)` links).
       - Note: `stazione_full.php` can return a non-hydrometric primary product
         such as `pluvio` on multi-sensor stations (observed on `TOS02004011`
         Canevara); fetching `LEGEND=1` with that returned `{primary}` still
         lists every related `idro_*` product on that station. If any kept
         `hysto=1` station unexpectedly returns an empty `stazione_full.php`,
         record that fact explicitly rather than guessing product availability.
     - **Edge-case and metadata-documentation witnesses:**
       - `GET https://www.sir.toscana.it/archivio/download.php?IDST=idro_p&IDS=TOS10005700`
         (witnessing that `(43.0, 11.0)` placeholder station `TOS10005700`
         Casamallecchi serves `2,192` genuine daily discharge rows `1961–1968`
         while emitting `(43.000, 11.000)` in its CSV header);
       - `hysto=0` exclusion witness pair:
         `GET https://www.sir.toscana.it/archivio/stazione_full.php?IDS=TOS03004423`
         (`0 B`) and
         `GET https://www.sir.toscana.it/archivio/download.php?IDST=idro_l&IDS=TOS03004423`
         (`21`-line header-only empty CSV);
       - WFS `DescribeFeatureType` XMLs for `geo:cf_idrometri` and
         `geo:cf_bacini_sottesi_2022`
         (`https://geo.sir.toscana.it/geoserver/geo/ows?service=WFS&version=1.0.0&request=DescribeFeatureType&typeName=...`)
         and any reachable anonymous official OpenToscana / SIR metadata pages
         linked from `/strati-gis` documenting `zero_idrometrico`, `quota`,
         `sup_kmq`, `gc`, or `zona`.
3. **Derive `native.parquet` deterministically and author private declarations
   and tests in `RivRetrieve/verification-evidence`:**
   - Derive `native.parquet` offline from the retained Step 1 + Step 2
     originals (recording explicit `derived_from` lineage and archiving as a
     manifest-bound collection per `verification-evidence` conventions, e.g.
     `it_sir-catalogue-native-<date>-v1`).
   - Author in `RivRetrieve/verification-evidence`:
     - `declarations/it_sir/station_metadata.json` (`schema_version: 1`,
       strictly matching `docs/station-metadata-review.md` — never embed
       `station_metadata_review` inside `catalogue.json`);
     - `declarations/it_sir/catalogue.json`;
     - `it_sir` archive and declaration bindings in `archive/test_bindings.py`
       (including `DeclarationBinding` mapping
       `maintenance/catalogue/it_sir/station_metadata.json` to
       `declarations/it_sir/station_metadata.json`) and cohort wiring in
       `verify.py` so `verify.py --catalogue-inputs` selects `it_sir`;
     - private source catalogue certification tests certifying Format v4
       `STATION_METADATA_FIELDS`, unit/CRS/sentinel support facts,
       `native.parquet` derivation, and `verify.py --catalogue-inputs` parity;
     - an extension of the single continuing private research record
       `research/it-sir-source-access.md` documenting Step 2 census totals,
       coordinate/elevation sentinel counts, withheld-field rationales, and
       verification results.

## Station universe, identity, and coordinates

- **Station universe (`223` river stations with `hysto=1`: `194`
  `Automatiche SIR` + `29` `Tradizionali`):**
  - Start from the `263` SIR-managed (`REG-TOS` + `SIM-PI`) stations in
    Step 1's retained `it-sir-ajax-idro-sir` (`223`) and
    `it-sir-ajax-idro-trad` (`40`), verified disjoint (`0` overlap). Assert
    disjointness and explicit Latin-1 decoding during `native.parquet`
    derivation.
  - **Exclude `28` `hysto=0` stations** (`17` automatic SIR + `11`
    traditional): SIR exposes no archive products for `hysto=0` stations
    (this also excludes `TOS03005402` *Strada dei 4 comuni*, which carries a
    `73.6 km` WFS northing typo).
  - **Exclude `12` non-river `hysto=1` stations:**
    - `4` marine/harbour: `TOS01005441` (*Portoferraio*, `Mare`),
      `TOS01005981` (*Livorno Mareografo*, `Mare`), `TOS02004055` (*Forte dei
      Marmi*, `Mare`/`mareografo`), `TOS03006000` (*Giglio Porto*, Isola del
      Giglio);
    - `4` Orbetello Lagoon internal gauges: `TOS13000007` (*Fibia interna*),
      `TOS13000008` (*Nassa interna*), `TOS13000009` (*Ansedonia interna*),
      `TOS13000010` (*Diga*, Orbetello) (note that the `4` external Orbetello
      Lagoon gauges from Step 1's WFS `geo:cf_idrometri` — `TOS03003111`,
      `TOS03003116`, `TOS03003117`, `TOS03003118` — are already absent from the
      `263`-station `ajax_stations.php` universe);
    - `3` lakes: `TOS02004081` (*Torre del Lago*, `Lago Massaciuccoli`),
      `TOS02004085` (*Padule Massaciuccoli*, `Lago Massaciuccoli`),
      `TOS03004508` (*Sbarchino*, `Lago di Chiusi`);
    - `1` karst cave: `TOS13000016` (*Equi Grotte*, Massa).
  - **Retain** the `4` Arno river *Sonde* (`TOS13000001`–`TOS13000004`:
    Rosano, Buonriposo, Fucecchio, Calcinaia) and the `6` named-river
    flood-detention gauges (*casse*: `TOS03004995`, `TOS15004335`–`TOS15004338`,
    `TOS15004865`).
- **`station_id`:** Verbatim `TOS*` station code (`id`), verified unique with
  zero blanks.
- **Coordinates and CRS (`EPSG:4326` on `220` valid-coordinate stations;
  `"unknown"` on `3` null-coordinate stations):**
  - **Mixed-source coordinate conversion (`origins.py`):** Because
    `PyprojCrsConversion` in `src/rivretrieve/_internal/catalogue_origins.py`
    operates solely on one `(x_column, y_column)` pair and returns `None` when
    either is absent, declare a provider-specific `FieldConversion` subclass in
    `origins.py` (reusing `pyproj` / `PyprojCrsConversion` for WFS rows) over
    the retained raw WFS (`EPSG:3003`) and AJAX (`EPSG:4326`) coordinate
    columns in `native.parquet`:
    - **`176` stations present in WFS `geo:cf_idrometri`:** Reproject native
      `EPSG:3003` (Monte Mario / Italy zone 1) coordinates to `EPSG:4326`.
      Verified on `2026-12-21`: all `176` kept WFS stations agree with
      `ajax_stations.php` 3-decimal WGS84 within `137.2 m` max (median
      `~35 m`).
    - **`47` non-WFS stations:** Fall back to native `EPSG:4326` coordinates
      from `ajax_stations.php` (confirmed `"WGS84 [°]"` in retained CSV
      headers), masking exact **`(43.0, 11.0)`** placeholder pairs on the
      **`3` traditional `hysto=1` stations** across distinct basins
      (`TOS10004750` *Praticello*, `TOS10005700` *Casamallecchi*,
      `TOS10005710` *Ornate*) to **`latitude = null, longitude = null`** (never
      dropping them and never publishing stacked fake `(43.0, 11.0)` points;
      raw coordinate columns remain verbatim in `native.parquet` for lineage),
      backed by the `TOS10005700` `idro_p` CSV witness serving `2,192` real
      observations.
  - **`STATION_CATALOGUE_ORIGINS["crs"]`:** Emit **`crs = "EPSG:4326"`** for
    the `220` stations with valid resolved coordinates and **`crs = "unknown"`**
    for the `3` null-coordinate placeholder stations (matching
    `ConstantCrsConversion(..., on_missing="unknown")` semantics via a paired
    provider CRS `FieldConversion` over the same coordinate inputs).

## Format v4 station metadata (`StationMetadataField`)

Publish directly in **Format v4** (`CATALOGUE_FORMAT_VERSION = 4`), declaring
`STATION_METADATA_FIELDS` in `origins.py` so `build_catalogue_metadata` emits
`station_metadata.parquet` and `metadata_fields.json` without a pass-through
`station_metadata.py` wrapper. Every fact in `support_facts` must resolve to a
direct (non-transformation), non-runtime source binding in
`build_inputs.inputs`.

### Source precedence and shared core mappings (all four core columns)

- **Source precedence across overlapping fields (`ajax_stations.php` vs. WFS
  `geo:cf_idrometri`):** Checked across all `176` kept WFS stations on
  `2026-12-21`: `name`/`nome` (`0` diffs), `provincia` (`0` diffs), `comune`
  (`0` substantive diffs; only `2` trailing spaces in WFS), and `quota` (`0`
  diffs `> 0.5 m`, `0` missing AJAX values filled by WFS). Therefore,
  **`ajax_stations.php` is the single primary source across all `223` stations**
  for `name`, `comune`, `provincia`, `fiume`, and `quota` (cross-checked
  against WFS during `native.parquet` derivation), while WFS `geo:cf_idrometri`
  contributes `EPSG:3003` coordinates, `zero_idrometrico`, `gc`, and `zona`
  (`176` stations), and WFS `geo:cf_bacini_sottesi_2022` contributes `sup_kmq`
  (`157` stations).

- **`name` → `core_column="station_name"`** (`String`, `223/223` non-null;
  verbatim from `ajax_stations.php`, trimming only outer markup).
- **`fiume` → `core_column="water_body_name"`** (`String`, `217/223` non-null;
  parsed from `<b>Fiume</b>` in `ajax_stations.php` description; `6` stations
  without a river label — `TOS13000001`–`TOS13000004`, `TOS10005400`,
  `TOS10005930` — remain `null`).
- **`quota` → `core_column="elevation_m"`** (`Float64`, `source_unit="m"`,
  `datum=None`, `datum_field=None` so emitted core `elevation_datum` remains
  `null`, because SIR states only `Quota staz. slm [m]` without naming a
  specific vertical datum such as IGM42/Genova vs. EVRF):
  - **Missing-elevation sentinel masking:** Mask **`quota == 0.0`** (`61`
    stations among the `223` kept river stations, including high inland gauges
    at `40–236 m` such as Greve, Ponte di Cesa, and Bilancino) to `null` in
    `quota` (preserving `quota_raw` verbatim in `native.parquet`), yielding
    `124` non-null elevations (`124` non-null + `61` masked `0.0` + `38` absent
    = `223`) and preserving genuine negative coastal-plain elevations such as
    `-0.23 m` at `TOS02004369` (*Bocca di Serchio*).
- **`sup_kmq` → `core_column="drainage_area_km2"`** (`Float64`,
  `source_unit="km2"`, from WFS `geo:cf_bacini_sottesi_2022`):
  - **Strict verbatim ID join:** Join `id_stazion == station_id` strictly
    verbatim (`157/223` exact matches). Leave the `1` upstream ID typo
    (`TO001004731` for `TOS01004731` *Ponte di Scandicci*, `280.71 km²`)
    unmapped (`drainage_area_km2 = null`) and document it in
    `STATION_METADATA_NOTICE`, `declarations/it_sir/station_metadata.json`, and
    `research/it-sir-source-access.md` rather than silently rewriting a foreign
    key.

### Curated provider-specific extras (`core_column=None`)

- **`zero_idrometrico`** (`Float64`, `172/223` non-null, `0` zeros remaining
  after marine/lagoon exclusions; stage gauge zero from WFS `geo:cf_idrometri`;
  set `source_unit="m"` backed by retained official source binding — e.g.,
  Step 1's `it-sir-excl-idro-l-15-form-TOS01004005` verbatim label
  `Zero idr. slm [m]` — or `None` if an alternative unit source is not bound).
- **`comune`** (`String`, `223/223` non-null; municipality name from
  `ajax_stations.php`).
- **`provincia`** (`String`, `223/223` non-null; 2-letter Italian province
  code from `ajax_stations.php`).
- **`gc`** (`String`, `176/223` non-null; WFS `geo:cf_idrometri` 5-value code:
  `GCTN`, `GCTS`, `GCVC`, `GCVI`, `GCVS`).
- **`zona`** (`String`, `176/223` non-null; WFS `geo:cf_idrometri` 26-value
  code corresponding to `cf_zoneallerta_395` alert zones).
- **Documentation discipline:** Follow `provider-ports.md` — author concise
  plain-English `StationMetadataField.description` with official `http`/`https`
  `reference_url` only where SIR/OpenToscana documentation supports the field;
  leave `description=None` for any field lacking official agency documentation
  rather than guessing from the field name.

### Explicitly withheld (`withheld_fields` in `declarations/it_sir/station_metadata.json`)

Account for every non-exposed raw source column and retained lineage column in
`native.parquet` per `docs/station-metadata-review.md` in
`RivRetrieve/verification-evidence`, including:

- **`count_pluvio_bac`:** Internal rain-gauge count per sub-catchment polygon
  in `geo:cf_bacini_sottesi_2022` (not river-station metadata).
- **`nome_bacin`:** Sub-catchment polygon label in `geo:cf_bacini_sottesi_2022`
  (redundant with `name` / `station_name`).
- **`description` (raw HTML):** Presentational popup markup in
  `ajax_stations.php` whose structured fields (`comune`, `provincia`, `fiume`,
  `quota`) are extracted into typed columns.
- **`sensors`:** Unstructured comma-separated sensor list from popup markup
  (sensor presence does not establish published archive products, as proved by
  `termometro acqua` in Step 1).
- **`hysto`, `manager`, `model`:** Internal selection/filtering fields already
  enforced by the Step 1/Step 2 river-archive station universe (`hysto=1`,
  `REG-TOS`/`SIM-PI`).
- **Duplicate WFS keys/fields and raw lineage columns:** WFS `nome`,
  `id_stazione`, `id_stazion`, overlapping WFS copies of `comune`/`provincia`/`quota`
  (superseded by `ajax_stations.php` primary columns), `quota_raw` (unmasked
  elevation lineage), and raw WFS/AJAX coordinate columns (projected into
  canonical `stations.parquet` coordinates).

## Products, availability, and Step 3 boundary

- **Three Step 2 products (`products.parquet`):**
  1. `discharge_daily`: `observed_property = "discharge"`, canonical
     `unit = "m3/s"`, `native_id = "idro_p"`
  2. `stage_daily`: `observed_property = "stage"`, canonical `unit = "m"`,
     `native_id = "idro_l"`
  3. `stage_daily_historical`: `observed_property = "stage"`, canonical
     `unit = "m"`, `native_id = "idro_h12"`
  - Leave Step 3 physical facts (`frequency`, `statistic`, `period_type`,
    `period_anchor`) as `"unknown"` in `products.parquet`, and supply a minimal
    catalogue-level `source_describer` using
    `generic_source_descriptions(artifact, None)` (`NOT_ESTABLISHED`) so
    `source_series.parquet`, `physical_facts.parquet`, and
    `series_claims.parquet` publish cleanly without pre-empting Step 3
    ([#1516](https://github.com/RivRetrieve/RivRetrieve/issues/1516)).
- **Station-product associations (`station_products.parquet`):**
  - Emit one row per `(station_id, product_id)` pair officially listed for that
    station across `{idro_p, idro_l, idro_h12}` in the retained Step 2
    `stazione_full.php` + `dati.php?LEGEND=1` census. Never emit unlisted pairs
    and never infer availability from station presence alone.
  - **`available`:** Only for `(station_id, product_id)` pairs empirically
    witnessed with non-empty observation rows in retained Step 1/Step 2 CSV
    originals (`TOS01004005` `idro_l` & `idro_p`, `TOS10004860` `idro_p` &
    `idro_l`, `TOS02004011` `idro_h12`, and Step 2's `TOS10005700` `idro_p`).
  - **`unknown`:** All other SIR-listed `(station_id, product_id)` pairs,
    recording that listing in SIR's archive legend does not by itself verify
    non-empty observations.
  - **Record bounds:** Leave `published_record_start_date` and
    `published_record_end_date` as `null` (neither `stazione_full.php` nor
    `dati.php?LEGEND=1` publishes full archive start/end dates; `getDataDetail`
    only passes a single default display year).

## `provider.json`, terms, and verbatim provenance parity

- **`provider.json` & verbatim `verified_public_recording` `SourceStatement`s:**
  - `kind="license"`: `exact_text = "Creative Commons Attribuzione-CondividiAlloStessoModo 4.0 Internazionale (CC BY-SA 4.0)"`
    from retained `terms/licenze.html` (`it-sir-terms-licenze`), matching
    `provider.json["license"]` verbatim.
  - `kind="citation"`: `exact_text = "Settore Idrologico e Geologico Regionale (SIR) - Regione Toscana. Dati distribuiti con licenza Creative Commons CC BY-SA 4.0."`
    from retained `terms/licenze.html` (`it-sir-terms-licenze`), matching
    `provider.json["citation"]` verbatim.
  - `kind="terms"`: verbatim Italian reuse, Attribution, and ShareAlike clauses
    from `terms/licenze.html` (all verified byte-exact against retained
    `terms/licenze.html`).
- **`STATION_METADATA_NOTICE`:** Identify Settore Idrologico e Geologico
  Regionale (SIR) — Regione Toscana under `CC BY-SA 4.0`, explain the `223`
  river-archive station universe (`194` `Automatiche SIR` + `29`
  `Tradizionali`, `hysto=1`), note exclusions (partner managers, `hysto=0`,
  marine/harbour/lagoon/lake/karst-cave gauges), document coordinate provenance
  (`176` WFS `EPSG:3003` → `EPSG:4326` + `47` AJAX WGS84) and sentinel masking
  (`(43.0, 11.0)` placeholder coordinates on `3` traditional stations; `quota ==
  0.00` missing-elevation sentinel on `61` stations; unstated vertical datum
  `slm`), and note the unmapped upstream `TO001004731` typo in
  `geo:cf_bacini_sottesi_2022`.

## Public integration, verification, and handoff

1. **Provider package, registration, gate enrollment, and docs sync on
   `port/it-sir`:**
   - Add `src/rivretrieve/_internal/providers/it_sir/` (`__init__.py`,
     `origins.py`, `generate_catalogue.py`, `declaration.py`) exporting
     `build_acquisition_provenance`, `STATION_CATALOGUE_ORIGINS`,
     `STATION_METADATA_FIELDS`, `STATION_METADATA_NOTICE`,
     `CATALOGUE_BUILD_DECLARATIONS`, and `NATIVE_TABLE_ACQUISITION_IDS` from
     `origins.py`, and `build_catalogue`, `write_catalogue`, and
     `read_catalogue_sources` from `generate_catalogue.py`.
   - Register `it_sir` as **`CatalogueOnly`** in
     `src/rivretrieve/_internal/provider_manifest.py` (with
     `catalogue=Path(__file__).with_name("catalogue")` in `declaration.py`) and
     enroll `it_sir` in the mandatory origin-gate registries:
     - `ORIGIN_GATE_ENROLLED_PROVIDERS` in
       `src/rivretrieve/_internal/catalogue_origins.py`,
     - `tests/test_internal_catalogue_origins.py`, and
     - `tests/test_catalogue_origin_certification.py`.
   - Copy the verified, reviewed Format v4 catalogue products into
     `src/rivretrieve/_internal/providers/it_sir/catalogue/`.
   - Regenerate `docs/station-metadata.md` via
     `uv run python docs/scripts/metadata_fields.py --write` and verify clean
     parity with `uv run python docs/scripts/metadata_fields.py --check`.
   - Add focused public tests for `it_sir` catalogue generation, sentinel and
     typo handling (`(43.0, 11.0)` → `null`, `quota == 0.00` → `null`,
     negative `-0.23 m` preserved, `TO001004731` left unmapped, Latin-1
     decoding), offline discovery (`rr.find(provider="it_sir")`,
     `rr.metadata("it_sir")`, `rr.metadata_fields("it_sir")`), and
     origin/lazy-pushdown contracts.
2. **Verification gates (both repositories):**
   - Public (`RivRetrieve/RivRetrieve` on `port/it-sir`):
     - `uv run pytest --logic-only` (including
       `tests/test_catalogue_origin_certification.py` and
       `tests/test_catalogue_lazy_pushdown.py`),
     - `uv run python docs/scripts/metadata_fields.py --check`,
     - `uv run ruff check` / `uv run ruff format --check` and `uv run ty check src`.
   - Private (`RivRetrieve/verification-evidence` on `main`):
     - `uv run --isolated --frozen python -B -m archive validate --catalogue inventory/collections.json`,
     - independent `archive fetch` byte-parity checks for the new Step 2
       collections (to a directory outside source checkouts),
     - `uv run --isolated --frozen python -B -m pytest -q`,
     - controlled coordinator verification (`verify.py --catalogue-inputs` with
       explicit reviewed public and private SHAs) passing dynamic
       `tests/source/test_station_metadata_sources.py` (strict v4 parity against
       `origins.STATION_METADATA_FIELDS`) and `it_sir` catalogue rebuild and
       origin certification tests.
3. **Public handoff:**
   - Merge the `RivRetrieve/verification-evidence` PR to `main` and the
     `RivRetrieve/RivRetrieve` PR to `port/it-sir` (**never `main`**) after
     independent review and passing checks.
   - Post a concise, safe public Step 2 handoff summary on
     [#1515](https://github.com/RivRetrieve/RivRetrieve/issues/1515) (keeping
     private originals out of public issues and `RivRetrieve/RivRetrieve`),
     close `#1515`, and confirm `#870` stays `- [ ] 🚧` (not ticked until
     Step 8 merges into `main`).

Step 2 is complete when the Step 2 archive collections, private declarations
and tests, extended `research/it-sir-source-access.md`, Format v4 catalogue
builder and packaged artifacts, `CatalogueOnly` registration, origin-gate
enrollment, and `docs/station-metadata.md` sync are merged (`verification-evidence`
`main` and `RivRetrieve` `port/it-sir`), all public and private verification
gates pass, and the safe public handoff summary is posted and `#1515` is
closed. Stop at the Step 2 handoff; do not begin Steps 3–7.
