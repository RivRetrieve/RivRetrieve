# Spain: MITECO & CEDEX Anuario de Aforos (`es_cedex`) — station catalogue and metadata

Establish Step 2 of the `es_cedex` provider port: archived Step 2 metadata CSV
and `afliq.csv` inputs plus deterministic `native.parquet` and private
declarations/certifiers in `RivRetrieve/verification-evidence`, a reproducible
network-free catalogue builder (`generate_catalogue.py` and `origins.py`),
approved packaged **Format v4** catalogue artifacts and descriptive station
metadata (`station_metadata.parquet` + `metadata_fields.json`), and
`CatalogueOnly` registration supporting offline discovery of the settled Step 1
scope.

Verified completion of the Step 2 work below completes
[#1452](https://github.com/RivRetrieve/RivRetrieve/issues/1452), Step 2 of
[Program #341](https://github.com/RivRetrieve/RivRetrieve/issues/341) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed [Step 1 vision](2026-12-20-es-cedex-source-scope-and-access.md)
([#1451](https://github.com/RivRetrieve/RivRetrieve/issues/1451)).

In `RivRetrieve/RivRetrieve`, target `port/es-cedex` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's own `main` branch and archive-intake conventions.
Treat earlier exploratory notes in `#341` strictly as leads; rely only on
verified retained originals.

## Inputs, captures, and offline reproducibility

Build the canonical catalogue strictly offline from verified retained originals
only, with zero live HTTP calls during `generate_catalogue.py` execution. Stage
all temporary captures, prepared packages, publication outputs, and independent
`archive fetch` checks **outside source checkouts** per
`docs/maintenance/evidence.md`:

1. **Reuse verified Step 1 evidence (`es_cedex-access-2026-12-20-v1`):**
   - Release `490375633` in `RivRetrieve/verification-evidence` (registered on
     `main` in `RivRetrieve/verification-evidence#259`, commit `c567786`)
     already retains:
     - MITECO's `es-cedex-miteco-ide-anuario` (`Condiciones` and prescribed
       `Fuente: «© Ministerio para la Transición Ecológica y el Reto Demográfico»`
       verified byte-exact in raw UTF-8) and `es-cedex-miteco-aviso-legal`;
     - CEH–CEDEX `es-cedex-aviso-legal-htm`, `es-cedex-default-asp`,
       `es-cedex-demarcaciones-asp`, and all 10 basin index pages;
     - official documentation originals `es-cedex-descripcion-tablas-pdf`
       (`Descripción_Tablas_Mto.pdf`, establishing `suprest`/`suprcnc` in `km²`
       and `alti`/`altimax` in `m`) and `es-cedex-anuario-memoria-2021-2022-pdf`
       (`AnuarioMemoria_2021_2022.pdf`, p. 24 establishing ETRS89 UTM 30N
       coordinates and p. 20 establishing 1,508 river station counts).
2. **Capture and archive Step 2 metadata CSVs (`es_cedex-catalogue-2026-12-20-v1`):**
   - Capture anonymously and serially (`>= 1.2 s` minimum interval,
     `User-Agent: RivRetrieve`, host-scoped static-RSA TLS
     `DEFAULT:AES256-GCM-SHA384` for `ceh.cedex.es` / `ceh-flumen64.cedex.es`)
     all **50 small metadata CSVs** across the 10 basins (~1 MB total):
     `estaf.csv`, `cdr.csv`, `gr_cuenca.csv`, `muni.csv`, and `prov.csv` for
     each of `GALICIA COSTA`, `CANTABRICO`, `DUERO`, `EBRO`, `GUADALQUIVIR`,
     `GUADIANA`, `JUCAR`, `MIÑO-SIL`, `SEGURA`, and `TAJO`.
   - Archive with paired `.body` (`role="publisher_original"`) and
     `.receipt.json` (`role="acquisition_receipt"`) members and validate via
     `python -B -m archive validate` and an independent `python -B -m archive fetch`.
   - Any maintained capture helper placed under
     `src/rivretrieve/_internal/providers/es_cedex/` must respect `TID251`
     (no direct HTTP client imports inside provider modules; Step 2 capture
     scripts may remain external until Steps 4–5 add host-scoped TLS support to
     shared transport).
3. **Capture and archive the 10 per-basin `afliq.csv` originals in a separate collection (`es_cedex-afliq-2026-12-20-v1`):**
   - Capture all **10 per-basin `afliq.csv` files** (~460.36 MB raw, ~80–90 MB
     compressed) in their own dedicated private collection so lightweight
     metadata fetches stay fast while Steps 2, 3, 5, and 6 share the exact
     retained 2021–2022 `afliq.csv` snapshot.
   - Validate via `python -B -m archive validate` and independent
     `python -B -m archive fetch` outside source checkouts.
4. **Build and archive deterministic `native.parquet` and private declarations:**
   - Generate `native.parquet` deterministically offline from the verified
     metadata and `afliq.csv` collections and publish it as a private native
     collection (e.g., `es_cedex-catalogue-native-2026-12-20-v1`).
   - Preserve all `1,508` `estaf.csv` rows, joined lookup fields
     (`corriente` from `cdr.csv`, `gr_cuenca` from `gr_cuenca.csv`, `munombre`
     from `muni.csv`, `prov_nombre` from `prov.csv`), raw lineage columns
     (`longwgs84`, `latwgs84`, `xutm30`, `yutm30`, `naa`, `naam`, `naai`,
     `num_cuenca`, `muni_id`, `hoja_id`, etc.), and empirical per-product
     non-empty `afliq.csv` presence booleans (`has_caudal`, `has_altura`,
     following `cl_dga` `BulkStore` precedent). Check empirically across all 10
     basins whether any station ID in `afliq.csv` is absent from `estaf.csv`;
     if any orphan occurs, document it explicitly and pause/escalate if
     material.
   - Add `declarations/es_cedex/catalogue.json`, register `es_cedex` archive
     bindings in `archive/test_bindings.py`, and add source catalogue
     certification tests (`tests/source/test_es_cedex_catalogue.py` and
     `tests/test_es_cedex_catalogue_evidence.py`) in
     `RivRetrieve/verification-evidence` certifying Format v4
     `STATION_METADATA_FIELDS`, unit/CRS support facts, `native.parquet`
     derivation, and `verify.py --catalogue-inputs` parity.
   - Extend the single continuing private research record
     `research/es-cedex-source-access.md` with the Step 2 findings: full
     10-basin empirical `afliq.csv` availability matrix (stage-only,
     discharge-only, both, neither, and any orphan IDs), lookup join counts,
     coordinate verification summary (38 upstream `longwgs84`/`latwgs84` errors
     `> 100 m`, 3 `xutm30` discrepancies, EStreams `1,440/1,440` `0.0 m`
     comparison, and 10-station independent OpenStreetMap reverse-geocoding
     check), `alti = 0` (`1299`) and blank `lugar` (`5913`) notes, and
     verification receipts.

## Station universe, identity, and coordinates

- **Station universe (`1,508` river gauging stations):** Retain all river
  gauges from the 10 basins' `estaf.csv` files (`953` active `serv=1`, `555`
  historical `serv=0`) without RivRetrieve-side station curation.
- **`station_id`:** Store `indroea` verbatim as `String` (`1,508` unique,
  digit-only, zero leading zeros), verifying uniqueness and zero blanks across
  all 10 basins.
- **Canonical coordinates from `xetrs89` / `yetrs89` (`EPSG:25830` → `EPSG:4326`):**
  - Supersede `#341`'s 2026-11-28 packed-DMS lead: empirical cross-checking
    across all `1,508` stations on 2026-12-20 proved severe upstream CEDEX bugs
    in `longwgs84`/`latwgs84` (`38` gauges `> 100 m` off, including dropped
    minus signs placing `9204` *Matauco* 419 km east and `9159` *Huarte* 258 km
    east in southern France, dropped leading zeroes in minutes shifting `9040`,
    `5048`, `5071`, `5053` by 31–58 km, stale latitude shifting `2133` by
    74 km, and `13` `seconds == 60` strings).
  - Following [si_arso/origins.py](../../src/rivretrieve/_internal/providers/si_arso/origins.py)
    (`ConstantCrsConversion`), [dk_vanda/origins.py](../../src/rivretrieve/_internal/providers/dk_vanda/origins.py),
    and [ee_est/origins.py](../../src/rivretrieve/_internal/providers/ee_est/origins.py)
    precedent, transform `xetrs89` / `yetrs89` offline using
    `PyprojCrsConversion(source_crs="EPSG:25830", target_crs="EPSG:4326")`
    and publish `crs = "EPSG:4326"` via `ConstantCrsConversion` (backed by
    `AnuarioMemoria_2021_2022.pdf` p. 24: *"las coordenadas UTM30 para su
    localización en el Datum ETRS89"*). Runtime users remain completely
    `pyproj`-free because coordinates are materialized offline into
    `stations.parquet`.
  - Independent verification on 2026-12-20 confirmed `1,508/1,508` non-null
    `xetrs89`/`yetrs89` values (including negative UTM30 eastings down to
    `-5,067 m` in western Galicia projecting cleanly to `-9.192°W`), `0.0 m`
    max distance across all `1,440/1,440` matched EStreams gauges, and `10/10`
    exact OpenStreetMap Nominatim reverse-geocoding hits across western Galicia
    (`1510`), eastern Girona (`9021`), and every discrepant station (`1306`,
    `2133`, `9204`, `9159`, `9040`, `5048`, `7047`, `1080`). Preserve
    `longwgs84`/`latwgs84` in `native.parquet` for lineage only.

## Format v4 station metadata (`StationMetadataField`)

Publish directly in **Format v4** (`CATALOGUE_FORMAT_VERSION = 4`), using
`StationMetadataField` in `origins.py` so `build_catalogue_metadata` emits both
`station_metadata.parquet` and `metadata_fields.json` without a thin
pass-through `station_metadata.py` wrapper. Trim fixed-width trailing space
padding on CEDEX CSV text fields cleanly and normalize blank strings to `null`
(notably station `5913`, which has a blank `lugar`). Lookup joins across all 10
basins (`cdr.csv`, `gr_cuenca.csv`, `muni.csv`, `prov.csv`) verified `0` misses
and `0` conflicting duplicates across all `1,508` stations on 2026-12-20:

- **Shared core mappings (4 native fields → 4 core roles):**
  1. `lugar` (`String`, `1,507/1,508` non-null; `5913` → `null`) →
     `core_column="station_name"`
  2. `corriente` (`String`, joined from `cdr.csv` via `num_cuenca`,
     `1,508/1,508`) → `core_column="water_body_name"`
  3. `suprest` (`Float64`, `source_unit="km²"`, `1,508/1,508`, backed by
     `Descripción_Tablas_Mto.pdf` p. 5: *"Superficie vertiente a la estación de
     aforos (km²)"*; using `Float64` so Format v4 lossless deduplication sets
     `in_extra=False`) → `core_column="drainage_area_km2"`
  4. `alti` (`Float64`, `source_unit="m"`, `1,501/1,508`, backed by
     `Descripción_Tablas_Mto.pdf` p. 5: *"Altura de la estación de aforos (m)"*;
     preserve `1299`'s `0.0` verbatim without guessing it is missing; using
     `Float64` so Format v4 lossless deduplication sets `in_extra=False`; no
     vertical datum published → `datum=None`, `datum_field=None`,
     `elevation_datum=null`) → `core_column="elevation_m"`
- **Provider-specific extra columns (`9` fields, `core_column=None`, exposed
  via `rr.metadata(sel, extra=True)`):**
  - Basin, administrative, and operational fields: `gr_cuenca` (`String`, from
    `gr_cuenca.csv`), `munombre` (`String`, from `muni.csv`), `prov_nombre`
    (`String`, from `prov.csv`), `serv` (`Int64`: `0` out of service, `1` in
    service), `cod_saih` (`String`, `606/1,508`).
  - Supplemental physical & caveat fields: `suprcnc` (`Float64`,
    `source_unit="km²"`, river-reach basin area per `Descripción_Tablas_Mto.pdf`),
    `altimax` (`Float64`, `source_unit="m"`, `720/1,508`, max catchment
    elevation per `Descripción_Tablas_Mto.pdf`), `comentario` (`String`,
    `597/1,508`), and `observ1` (`String`, `543/1,508`, carrying official
    rating-curve and revision caveats).
- **Format v4 build-input & export contract (`publication.py:_bind_catalogue_build_inputs_v4`):**
  Every fact named in `StationMetadataField.support_facts` must resolve to a
  direct (non-transformation), non-runtime source binding listed in
  `build_inputs.inputs` (`adopted_facts`). Export `build_acquisition_provenance`
  and `STATION_METADATA_FIELDS` from `origins.py`, and `build_catalogue` and
  `write_catalogue` from `generate_catalogue.py`.
- **Explicitly excluded from station-metadata exposure (retained in
  `native.parquet` for lineage only):**
  - Empty observation-note slots `observ2`–`observ5` (`0/1,508` populated);
  - Internal numeric join/map keys (`num_cuenca`, `muni_id`, `hoja_id`);
  - Edition-dependent year counts (`naa`, `naam`, `naai`);
  - Raw projected/geographic coordinate columns (`xutm`, `yutm`, `xutm30`,
    `yutm30`, `long`, `lat`, `longwgs84`, `latwgs84`, `xetrs89`, `yetrs89`).

## Products, availability, and Step 3 boundary

- **Two Step 1 products (`products.parquet`):**
  1. `caudal`: `observed_property = "discharge"`, canonical `unit = "m3/s"`,
     `native_id = "caudal"`
  2. `altura`: `observed_property = "stage"`, canonical `unit = "m"`,
     `native_id = "altura"`
  - Leave Step 3 physical facts (`frequency`, `statistic`, `period_type`,
    `period_anchor`) as `"unknown"` in `products.parquet` until Step 3
    ([#1453](https://github.com/RivRetrieve/RivRetrieve/issues/1453))
    establishes and certifies them.
  - Supply a minimal catalogue-level `source_describer` using
    `generic_source_descriptions(artifact, None)`, keeping `source_unit` and
    Step 3 `PhysicalFacts` fields `NOT_ESTABLISHED` so `source_series.parquet`,
    `physical_facts.parquet`, and `series_claims.parquet` publish cleanly
    without pre-empting Step 3.
- **Empirical availability (`station_products.parquet`, `1,508 × 2 = 3,016`
  rows):**
  - Following `cl_dga`'s static `BulkStore` precedent, derive per-product
    availability deterministically from the retained 2021–2022 `afliq.csv`
    files (Cantábrico alone has 29 stage-only stations and 1 discharge-only
    station, proving `estaf.csv` `naa` cannot predict per-product presence):
    - **`available`:** Station has at least one non-empty value for that
      product in the retained 2021–2022 `afliq.csv` snapshot (with
      `availability_reason` noting that continuous coverage across requested
      periods is not implied).
    - **`unavailable`:** Station has zero non-empty values for that product in
      the retained 2021–2022 `afliq.csv` snapshot.
  - **Published record dates:** Leave `published_record_start_date = null` and
    `published_record_end_date = null` in `station_products.parquet` until
    Steps 3–4 establish sentinel and date-boundary semantics.

## `provider.json`, terms, and multi-issuer provenance parity

Per the settled Step 1 vision and [docs/catalogue-provenance.md](../../docs/catalogue-provenance.md):

- **`provider.json` scalars:**
  - `license = null` (neither MITECO, CEDEX, nor `datos.gob.es` declares an
    SPDX licence identifier).
  - `citation` = verbatim MITECO prescribed attribution wording
    (`Fuente: «© Ministerio para la Transición Ecológica y el Reto Demográfico»`),
    matching `verified_catalogue_terms` verbatim.
- **Verbatim `verified_public_recording` statements & multi-issuer separation:**
  - Bind `kind="terms"` (MITECO `Condiciones` clause) and `kind="citation"`
    (`Fuente: «© Ministerio para la Transición Ecológica y el Reto Demográfico»`)
    to retained Step 1 recording `es-cedex-miteco-ide-anuario` (raw UTF-8 byte
    parity verified on 2026-12-20; no paraphrase or translation inside
    `exact_text`).
  - Keep each issuing body's statements strictly on its own `SourceRecord`:
    bind `provider.citation` solely to **MITECO** as statutory owner/issuer
    (`len({source.issuer ...}) == 1`). If **CEH–CEDEX** is recorded as portal
    `operator` on MITECO's `SourceRecord` (via
    `build_selected_acquisition_provenance`), do not attach CEH's
    `aviso_legal.htm` as a `SourceStatement` on MITECO's `SourceRecord`; use a
    separate `SourceRecord` for CEH–CEDEX if recording a CEH `SourceStatement`
    in `provenance.json`.
- **`STATION_METADATA_NOTICE`:** State MITECO & CEH–CEDEX publisher identity
  (9 *Confederaciones Hidrográficas* + Augas de Galicia), MITECO's free-reuse
  and attribution terms alongside CEH's site-wide legal notice / informative
  and provisional caveats, `EPSG:25830 → EPSG:4326` offline coordinate
  projection from `xetrs89`/`yetrs89`, and that `suprest` is station catchment
  area (distinct from river-reach `suprcnc`) while `alti` carries no published
  vertical datum.

## Public integration, verification, and handoff

1. **Provider package, registration, and shared-gate alignment on
   `port/es-cedex`:**
   - Add `src/rivretrieve/_internal/providers/es_cedex/` (`__init__.py`,
     `origins.py`, `generate_catalogue.py`, lazy `declaration.py` with
     `CatalogueOnly()` and baseline `service_policies` on
     `https://ceh.cedex.es` so `rr.policy("es_cedex")` works immediately, and
     the approved packaged Format v4 `catalogue/` directory: `format.json`,
     `provider.json`, `products.parquet`, `stations.parquet`,
     `station_products.parquet`, `source_series.parquet`,
     `physical_facts.parquet`, `series_claims.parquet`,
     `station_metadata.parquet`, `metadata_fields.json`, `provenance.json`,
     `provenance_*.parquet`, `croissant.json`).
   - Register `es_cedex` in `src/rivretrieve/_internal/provider_manifest.py`
     (`CatalogueOnly()` until Step 5 `#1455`),
     `src/rivretrieve/_internal/catalogue_origins.py`
     (`ORIGIN_GATE_ENROLLED_PROVIDERS`), and
     `src/rivretrieve/_internal/catalogues/artifact.py`
     (`ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`).
   - Add a minimal Step 2 placeholder `docs/providers/es_cedex.md` (with the
     opening summary and `| Request policy |` row so `tests/test_documentation.py`
     stays green; replaced with full user docs in Step 7 `#1457`) and
     regenerate `docs/_generated/reference-tables.md` (`scripts/generate_reference.py`),
     `docs/station-metadata.md` (`docs/scripts/metadata_fields.py`), and
     `docs/request-policies.md` so all doc/policy reference checks stay green.
2. **Tests, Format v4 coexistence, and controlled verification:**
   - Enroll `es_cedex` in `tests/test_catalogue_origin_certification.py`
     (updating Format v4 `expected_names` and `unchanged` parity to include
     `metadata_fields.json`, adding the `ConstantCrsConversion` branch in
     `_assert_reviewed_crs`, and updating receipt sets),
     `tests/test_packaging_carries_catalogues.py`, and
     `tests/test_internal_catalogue_origins.py`. Do not enroll `es_cedex` in
     the legacy v3 `tests/_provenance.py` helper; instead, add `es_cedex` to
     the legacy-projection exclusion sets in `tests/test_catalogue_evidence.py`
     and cover it via Format v4 metadata-lineage checks.
   - Update manifest-wide provider/policy count assertions and Format v3/v4
     coexistence checks on `port/es-cedex` (branched from `4bbf0c57`, where the
     31 existing built-ins remain Format v3) without weakening v3 guarantees:
     `tests/test_discovery.py`, `tests/test_frequency.py`,
     `tests/test_provider_service_policies.py`, `tests/test_documentation.py`,
     `tests/test_reference_contracts.py`, `tests/test_catalogue_lazy_pushdown.py`,
     `tests/test_catalogue_descriptor.py` (reading `metadata_fields.json` in
     `_inputs()` when present), `tests/test_station_metadata.py` (allowing
     `MetadataField | StationMetadataField` and mapping `es_cedex`'s
     `selection.json`), and `tests/test_station_metadata_areas.py` (adding
     `es_cedex` and a Format v4 branch).
   - Add focused offline tests (`tests/test_es_cedex_catalogue.py`) covering
     `rr.find(provider="es_cedex")`, `rr.metadata(..., extra=False)`,
     `rr.metadata(..., extra=True)`, `rr.metadata_fields("es_cedex")`,
     `rr.describe("es_cedex")`, `rr.policy("es_cedex")`, `crs="EPSG:4326"`
     coordinate spot-checks (including negative-easting Galicia `1510` and
     discrepant DMS stations `9204`, `9159`, `2133`), empirical
     `station_products` availability, and `CatalogueOnly` observation refusal.
   - Verify relevant public test suites (`test_station_metadata_packaging.py`,
     `test_station_metadata_v4.py`, `test_catalogue_lazy_pushdown.py`,
     `test_catalogue_descriptor.py`, `test_station_metadata.py`,
     `test_station_metadata_areas.py`, `test_catalogue_evidence.py`,
     `test_provider_service_policies.py`, `test_reference_contracts.py`,
     `test_documentation.py`, `test_package.py`) pass on `port/es-cedex`.
   - Run controlled `verify.py --catalogue-inputs` from
     `RivRetrieve/verification-evidence` against the exact reviewed SHAs of
     both repositories and confirm all `es_cedex` certification checks pass
     with zero skips or missing inputs.
3. **Completion handoff:**
   - Merge the `RivRetrieve/verification-evidence` Step 2 PR to `main` and the
     `RivRetrieve/RivRetrieve` Step 2 PR to `port/es-cedex` (**never `main`**),
     confirming all checks pass on the actual merged targets.
   - Post a concise, safe public handoff summary on
     [#1452](https://github.com/RivRetrieve/RivRetrieve/issues/1452) (keeping
     private originals out of public issues), mark `#1452` complete (closed),
     and update `#870`'s status note to reflect Step 2 progress while keeping
     `- [ ] 🚧` (not ticked until Step 8 merges into `main`).

Step 2 is complete when the Step 2 archive collections, `native.parquet`,
private declarations/certifiers, extended `research/es-cedex-source-access.md`,
reproducible offline Format v4 catalogue builder, packaged artifacts,
`CatalogueOnly` registration, public and controlled `verify.py` tests, and safe
public handoff on `#1452` are all merged and verified. Stop at the Step 2
handoff; do not begin Steps 3–7.
