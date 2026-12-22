# Spain (Catalonia): ACA Internal River Basins (`es_aca`) — station catalogue and metadata

Establish Step 2 of the `es_aca` provider port: capture the bounded Step 2
station-metadata and 5-minute station-product census originals and
deterministically derived `native.parquet` in `RivRetrieve/verification-evidence`,
author the Format v4 station-metadata review declaration
(`declarations/es_aca/station_metadata.json`), catalogue declaration
(`declarations/es_aca/catalogue.json`), archive bindings, `verify.py` cohort
wiring, and private source-certification tests, extend
`research/es-aca-source-access.md`, and land a reproducible strictly offline
**Format v4** catalogue builder (`origins.py`, `generate_catalogue.py`),
approved packaged catalogue artifacts, `CatalogueOnly` registration,
origin-gate enrollment, `docs/station-metadata.md` sync, and public/private
verification on `port/es-aca`.

Verified completion of the Step 2 work below completes
[#1552](https://github.com/RivRetrieve/RivRetrieve/issues/1552), Step 2 of
[Program #542](https://github.com/RivRetrieve/RivRetrieve/issues/542) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed [Step 1 vision](2026-12-22-es-aca-source-scope-and-access.md)
([#1551](https://github.com/RivRetrieve/RivRetrieve/issues/1551)).

In `RivRetrieve/RivRetrieve`, target `port/es-aca` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's own `main` branch and archive-intake conventions
(including `docs/station-metadata-review.md`). Rely only on verified retained
originals.

## Inputs, captures, and offline reproducibility

Build the canonical catalogue strictly offline from verified retained originals
only, with **zero live HTTP calls** during `generate_catalogue.py` execution:

1. **Reuse verified Step 1 evidence (`es_aca-access-2026-12-22-v1`):**
   - Registered on `RivRetrieve/verification-evidence` `main` in
     `RivRetrieve/verification-evidence#297` (`6e2e8447`, release `492705039`,
     manifest SHA-256
     `3ba7e4bfbff1702577ff92bcd4b47e017658f7eaaf59af6960a870dee019e980`):
     - `es-aca-hprm-summary-stations` (`99` distinct `codi_estacio`: `91` `EA*`
       river gauges + `8` `E<digits>` reservoirs; empirical daily `Cabal riu`
       and `Nivell riu` per-station availability in `hprm-xuw7`);
     - `es-aca-view-hprm-xuw7`, `es-aca-view-mmzz-keb8`, and
       `es-aca-view-9evs-b5nk` (Socrata view metadata JSONs);
     - `es-aca-terms-avis-legal` (`bodies/es-aca-terms-avis-legal.html`),
       `es-aca-terms-llicencies` (`bodies/es-aca-terms-llicencies.html`), and
       `es-aca-publisher-aca-inici` (`bodies/es-aca-publisher-aca-inici.html`)
       for verbatim Catalan `terms` and `citation` statements.
2. **Capture and archive a bounded Step 2 supplemental support collection:**
   - Capture politely (anonymous, `User-Agent: RivRetrieve`, serial, `>= 1.0 s`
     minimum interval, honoring `analisi.transparenciacatalunya.cat/robots.txt`
     `Crawl-delay: 1`) into a manifest-bound collection (e.g.,
     `es_aca-catalogue-<date>-v1`, validated per the `verification-evidence`
     README via `archive validate` and independent `archive fetch` byte-parity
     check to a fresh directory outside source checkouts) with paired raw
     bodies and HTTP receipts (`Set-Cookie` omitted) covering:
     - `https://sig.gencat.cat/robots.txt` (`HTTP 200`; permits `RivRetrieve`,
       blocking only listed SEO bots);
     - ACA OGC WFS `GetCapabilities`
       (`https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=GetCapabilities&VERSION=2.0.0`,
       declaring `<DefaultCRS>EPSG:25831</DefaultCRS>` for
       `AIGUA:AIGUA_XARXES_CONTROL_AUTO`);
     - ACA WFS `DescribeFeatureType` for `AIGUA:AIGUA_XARXES_CONTROL_AUTO`;
     - ACA WFS `GetFeature` GeoJSON for `AIGUA:AIGUA_XARXES_CONTROL_AUTO`
       (`OUTPUTFORMAT=application/json`; `529` features as of `2026-12-22`,
       matching `91/91` `EA*` stations 1:1 with `0` multi-tuple conflicts);
     - small WGS84 coordinate-corroboration sample from deprecated `2bwe-vgpr`
       (`utm_x`, `utm_y`, `lat`, `long` confirming `0.00 m` `EPSG:25831`
       ETRS89 parity vs. `~240 m` ED50 error; captured solely as a CRS witness
       while `2bwe-vgpr` remains excluded from v1 products and availability per
       Step 1);
     - empirical 5-minute station-product censuses across all `91` `EA*`
       stations on `mmzz-keb8` (`1996–2009`) and `9evs-b5nk` (`2010–2019`) via
       batched indexed `codi_estacio IN (...)` SoQL queries grouped by
       `codi_estacio,tipus_variable` (returning per-station `count(*)`,
       `min(dia)`, `max(dia)`), plus both `codi_estacio NOT IN (...)`
       zero-extra-station witnesses confirming `0` stations outside `hprm-xuw7`
       in `mmzz-keb8` and `9evs-b5nk`.
   - If live counts drift slightly on capture day under the same open terms,
     record actual retained counts and note any delta against `2026-12-22`;
     pause and escalate to the maintainer only on a material contradiction
     (such as an admitted `EA*` station missing from WFS, unexpected non-`EA*`
     river stations appearing in `mmzz-keb8`/`9evs-b5nk`, or a CRS mismatch).
3. **Derive `native.parquet` deterministically and author private declarations
   and tests in `RivRetrieve/verification-evidence`:**
   - Derive `native.parquet` offline from the retained Step 1 + Step 2
     originals (recording explicit `derived_from` lineage and archiving as a
     manifest-bound collection, e.g. `es_aca-catalogue-native-<date>-v1`).
   - Author in `RivRetrieve/verification-evidence`:
     - `declarations/es_aca/station_metadata.json` (`schema_version: 1`,
       strictly matching `docs/station-metadata-review.md` — never embed
       `station_metadata_review` inside `catalogue.json`);
     - `declarations/es_aca/catalogue.json`;
     - `es_aca` archive and declaration bindings in `archive/test_bindings.py`
       (including `DeclarationBinding` mapping
       `maintenance/catalogue/es_aca/station_metadata.json` to
       `declarations/es_aca/station_metadata.json`) and cohort wiring in
       `verify.py` so `verify.py --catalogue-inputs` selects `es_aca`;
     - private source catalogue certification tests certifying Format v4
       `STATION_METADATA_FIELDS`, CRS/unit support facts, `native.parquet`
       derivation, and `verify.py --catalogue-inputs` parity;
     - an extension of the single continuing private research record
       `research/es-aca-source-access.md` documenting Step 2 WFS reconciliation,
       5-minute empirical availability totals, CRS proof, withheld-field
       rationales, and verification results.

## Station universe, identity, coordinates, and products

- **Station universe (`91` `EA*` river gauging stations):**
  - Keep all `91` `EA*` stations from `hprm-xuw7` verbatim under ACA's exact
    `codi_estacio` (verified unique with zero blanks; `mmzz-keb8` and
    `9evs-b5nk` contain `0` stations outside `hprm-xuw7`).
  - Retain all `20` composite `EA*_*` river-gauge codes verbatim (e.g.,
    `EA005_C4005`, `EA085_C4085`, `EA085_C4085_EA120`, `EA093_C4007`,
    `EA121_C4121_E09`; `0` bare-prefix duplicates exist in `hprm-xuw7`, and
    the Socrata datasets publish only `Cabal riu` / `Nivell riu` for them),
    the `3` ACA-operated Riu de Siurana gauges tagged `conca = "L'ebre"`
    (`EA041`, `EA111`, `EA112`, verified non-overlapping with `es_cedex`
    `#341`), the `2` `EA*` stations carrying WFS `DESC_TIPO_ESTACION =
    "Qualitat Superficials"` that publish river discharge/stage in `hprm-xuw7`,
    and retired `EA072a` (*Sant Joan de les Abadesses (històrica)*).
  - Exclude all `E<digits>` reservoir stations (`E01`–`E18`, *Embassament de
    ...*) across all three Socrata views.
- **Coordinates and CRS (`EPSG:25831` → `EPSG:4326` on all `91` stations):**
  - Use canonical sub-metre `VALOR_UTM_X` / `VALOR_UTM_Y` from WFS
    `AIGUA:AIGUA_XARXES_CONTROL_AUTO` (resolving all three minor `1–5 m`
    coordinate/casing drifts observed in `hprm-xuw7` on `EA056`, `EA058`, and
    `EA116`).
  - Reproject via shared `PyprojCrsConversion` (`EPSG:25831` → `EPSG:4326`)
    and `ConstantCrsConversion(ConversionName(...), crs="EPSG:4326",
    coordinate_columns=(NativeColumn("VALOR_UTM_X"),
    NativeColumn("VALOR_UTM_Y")), on_missing="unknown", ...)` (or equivalent
    verified `EPSG:4326` CRS origin when all `91` stations have non-null
    coordinates) in `origins.py`.
- **Catalogue products (`4` unified products) and empirical availability:**
  - Expose `4` unified catalogue products:
    1. `daily_discharge` (`hprm-xuw7`, `Cabal riu`, `m³/s`)
    2. `daily_stage` (`hprm-xuw7`, `Nivell riu`, `m`)
    3. `5min_discharge` (unifying `mmzz-keb8` `1996–2009` and `9evs-b5nk`
       `2010–2019` by date window, `Cabal riu`, `m³/s`)
    4. `5min_stage` (unifying `mmzz-keb8` `1996–2009` and `9evs-b5nk`
       `2010–2019` by date window, `Nivell riu`, `m`)
  - Keep temporal/statistic fields conservative (`unknown`) where not yet
    formally proven in Step 3 (`#1553`), supplying a Step 2 `source_describer`
    to `build_catalogue_metadata` (required whenever `products.parquet` is
    non-empty before `config.py`/`series.py` exist) and updating them in
    Step 3 once formal series semantics are established.
  - Populate `station_products.parquet` strictly from the verified empirical
    per-station availability across `hprm-xuw7` (Step 1
    `es-aca-hprm-summary-stations`) and the batched Step 2 censuses on
    `mmzz-keb8` and `9evs-b5nk` (never inferring 5-minute availability from
    daily availability).

## Format v4 station metadata (`StationMetadataField`) and provenance

Publish directly in **Format v4** (`CATALOGUE_FORMAT_VERSION = 4`), declaring
`STATION_METADATA_FIELDS` in `origins.py` so `build_catalogue_metadata` emits
`station_metadata.parquet` and `metadata_fields.json` without a pass-through
`station_metadata.py` wrapper:

- **Shared core column (`1`):**
  - `DESC_ESTACION` → `core_column="station_name"` (`String`, `91/91`,
    canonical WFS station name).
- **Absent core concepts (document in `limitations` in
  `declarations/es_aca/station_metadata.json`, never in `withheld_fields`):**
  - `water_body_name`: neither Socrata nor WFS publishes a standalone river
    name column (`DESC_CUENCA`/`DESC_SUBCUENCA` are basin/sub-basin names, and
    river names appear only embedded inside free-text `DESC_VARIABLE`). Do not
    regex-fabricate `water_body_name`.
  - `elevation_m` / `elevation_datum`: not published in Socrata or WFS.
  - `drainage_area_km2`: not promoted to core because WFS `COD_UNIDAD_MEDIDA`
    is `null` on all `529` features and no official ACA/IDEC specification
    explicitly declares `km²` for `AIGUA_XARXES_CONTROL_AUTO`.
- **Curated provider-specific `extra=True` columns (`5`, `core_column=None`,
  all sourced from WFS `AIGUA:AIGUA_XARXES_CONTROL_AUTO`):**
  - `DESC_CUENCA` (`String`, `91/91`, basin name);
  - `DESC_SUBCUENCA` (`String`, `91/91`, sub-basin name);
  - `DESC_TERMINO_MUNICIPAL` (`String`, `91/91`, municipality name);
  - `DESC_TIPO_ESTACION` (`String`, `91/91`, ACA station type: `Aforament`,
    `Aforament -riu`, or `Qualitat Superficials`);
  - `Superfície de conca drenada` (`Float64`, `core_column=None`,
    `source_unit=None`, `90/91`, `null` on retired `EA072a` — pivoted verbatim
    from `DESC_TIPO_CONSTANTE == "Superfície de conca drenada"` / `VALOR`,
    preserving published catchment areas honestly with an explicit
    unstated-unit caveat).
  - Follow the v4 provider-column documentation policy: author concise
    plain-English `description` and official `http`/`https` `reference_url`
    where ACA documents a field, or leave `description=None` when ACA publishes
    no explicit documentation rather than guessing.
- **Explicitly `withheld_fields` (recorded in
  `declarations/es_aca/station_metadata.json` with reasons and disjoint
  `(source_scope, field)` pairs — e.g., WFS fields under the WFS scope / `null`
  and Socrata duplicates under a distinct Socrata scope):**
  - WFS fields: `OBJECTID` (internal GIS surrogate key), `VALOR_UTM_X` /
    `VALOR_UTM_Y` (redundant projected coordinates reprojected to `EPSG:4326`),
    `DESC_TIPO_CONSTANTE` and raw unpivoted `VALOR` (key-value constant pair
    pivoted into `Superfície de conca drenada`; verify during capture that no
    other `DESC_TIPO_CONSTANTE` values appear on `EA*` stations),
    `COD_UNIDAD_MEDIDA` (always null across all `529` features), and
    variable/observation-level fields (`DESC_TIPO_VARIABLE`, `COD_VARIABLE`,
    `DESC_VARIABLE`, `DESC_UNIDAD_MEDIDA`, `DATA_ULTIMA_DADA`).
  - Redundant Socrata station-level duplicates superseded by canonical WFS
    columns (`estacio`, `conca`, `subconca`, `utm_x`, `utm_y`).
- **`provider.json` provenance and `STATION_METADATA_NOTICE`:**
  - Leave `license=None` (Socrata view metadata uses `"SEE_TERMS_OF_USE"` with
    no short licence identifier), and set `provider.json["citation"]` verbatim
    to the Catalan `kind="citation"` `SourceStatement` so
    `(provider.json["license"], provider.json["citation"])` matches
    `verified_catalogue_terms` identically.
  - Record verbatim Catalan `kind="terms"` and `kind="citation"`
    `SourceStatement` entries verified byte-exact against retained Step 1
    `bodies/es-aca-terms-avis-legal.html` and
    `bodies/es-aca-terms-llicencies.html` (keeping the single `<li>`
    attribution clause single-line matching the retained HTML).
  - `STATION_METADATA_NOTICE` identifies ACA / Generalitat de Catalunya, the
    `91`-station `EA*` universe (including the 3 non-overlapping Siurana gauges
    and excluding `E<digits>` reservoirs), WFS `EPSG:25831` → `EPSG:4326`
    coordinate provenance, and the unstated-unit caveat on
    `Superfície de conca drenada` plus absent `water_body_name` and
    `elevation_m`.

## Public integration, verification, and handoff

1. **Provider package, registration, gate enrollment, and docs sync on
   `port/es-aca`:**
   - Add `src/rivretrieve/_internal/providers/es_aca/` (`__init__.py`,
     `origins.py`, `generate_catalogue.py`, `declaration.py`) exporting the
     standard catalogue origin and builder symbols.
   - Register `es_aca` as **`CatalogueOnly`** in
     `src/rivretrieve/_internal/provider_manifest.py` (with
     `catalogue=Path(__file__).with_name("catalogue")` and `service_policies`
     carrying the `PublisherServicePolicy` for `operations=("catalogue_capture",)`
     honoring `Crawl-delay: 1` in `declaration.py`) and enroll `es_aca` in:
     - `ORIGIN_GATE_ENROLLED_PROVIDERS` in
       `src/rivretrieve/_internal/catalogue_origins.py`,
     - `tests/test_internal_catalogue_origins.py`,
     - `tests/test_catalogue_origin_certification.py`, and
     - repo-wide built-in provider contract registries/counts so `--logic-only`
       passes cleanly (`tests/_provenance.py`, `tests/conftest.py`,
       `tests/test_catalogue_descriptor.py`,
       `tests/test_catalogue_lazy_pushdown.py`, `tests/test_documentation.py`,
       `tests/test_frequency.py`, `tests/test_provider_service_policies.py`,
       and `tests/test_reference_contracts.py`).
   - Add a minimal Step 2 `CatalogueOnly` provider doc stub at
     `docs/providers/es_aca.md` (with the required `Station metadata` and
     `Request policy` summary rows) plus its `mkdocs.yml` nav entry, and
     regenerate generated reference tables (`docs/station-metadata.md` via
     `uv run python docs/scripts/metadata_fields.py --write`, and
     `docs/request-policies.md` / `docs/_generated/reference-tables.md` via
     `scripts/generate_reference.py`) so documentation and reference-contract
     tests pass cleanly (full user documentation remains in Step 7 `#1557`).
   - Copy the verified, reviewed Format v4 catalogue products into
     `src/rivretrieve/_internal/providers/es_aca/catalogue/`.
   - Add focused public tests covering `es_aca` offline catalogue generation,
     `EPSG:25831` → `EPSG:4326` conversion, `E<digits>` reservoir exclusion,
     `91` `EA*` station retention (including composite `EA*_*`, Siurana, and
     `EA072a` null area), empirical 4-product discovery
     (`selection = rr.find(provider="es_aca")`, `rr.metadata(selection)`,
     `rr.metadata(selection, extra=True)`, `rr.metadata_fields("es_aca")`),
     and lazy-pushdown/origin contracts.
2. **Verification gates (both repositories):**
   - Public (`RivRetrieve/RivRetrieve` on `port/es-aca`):
     - `uv run pytest --logic-only` (including
       `tests/test_catalogue_origin_certification.py` and
       `tests/test_catalogue_lazy_pushdown.py`),
     - `uv run python docs/scripts/metadata_fields.py --check`,
     - `uv run ruff check`, `uv run ruff format --check`, and `uv run ty check src`.
   - Private (`RivRetrieve/verification-evidence` on `main`):
     - `uv run --isolated --frozen python -B -m archive validate --catalogue inventory/collections.json`,
     - independent `archive fetch` byte-parity checks for the new Step 2
       collections (outside source checkouts),
     - `uv run --isolated --frozen python -B -m pytest -q`,
     - controlled coordinator verification (`verify.py --catalogue-inputs` with
       explicit reviewed public and private SHAs) passing dynamic
       `tests/source/test_station_metadata_sources.py` (strict v4 parity
       against `origins.STATION_METADATA_FIELDS`) and `es_aca` catalogue
       rebuild and origin certification tests.
3. **Public handoff:**
   - Merge the `RivRetrieve/verification-evidence` PR to `main` and the
     `RivRetrieve/RivRetrieve` PR to `port/es-aca` (**never `main`**) after
     independent review and passing checks.
   - Post a concise, safe public Step 2 handoff summary on
     [#1552](https://github.com/RivRetrieve/RivRetrieve/issues/1552) (keeping
     private originals out of public issues and `RivRetrieve/RivRetrieve`),
     close `#1552`, and confirm `#870` stays `- [ ] 🚧` (not ticked until
     Step 8 merges into `main`).

Step 2 is complete when the Step 2 archive collections, private declarations
and tests, extended `research/es-aca-source-access.md`, Format v4 catalogue
builder and packaged artifacts, `CatalogueOnly` registration, origin-gate
enrollment, and `docs/station-metadata.md` sync are merged
(`verification-evidence` `main` and `RivRetrieve` `port/es-aca`), all public
and private verification gates pass, and the safe public handoff summary is
posted and `#1552` is closed. Stop at the Step 2 handoff; do not begin
Steps 3–7.
