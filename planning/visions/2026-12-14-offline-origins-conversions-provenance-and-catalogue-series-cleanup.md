# Offline Origins Conversions, Provenance Helpers, and `catalogue_series.py` Cleanup

- **Associated discussion issue:** [RivRetrieve/RivRetrieve#1242](https://github.com/RivRetrieve/RivRetrieve/issues/1242) (Part of Program [#1239](https://github.com/RivRetrieve/RivRetrieve/issues/1239); audit evidence in [#1214](https://github.com/RivRetrieve/RivRetrieve/issues/1214), P3-3 and P3-4).
- **Completion relationship:** Implementing this vision completes [#1242](https://github.com/RivRetrieve/RivRetrieve/issues/1242).

## Outcome

Consolidate duplicated `FieldConversion` subclasses and `selection.json`-driven acquisition-provenance boilerplate across offline `origins.py` modules, fix per-row `pyproj` construction, origin-gate enforcement, and stale `"catalogue-only"` labels, remove the 6 redundant `catalogue_series.py` wrappers, and cleanly republish all 14 affected packaged catalogues through the private `verification-evidence` coordinator so committed `catalogue/provenance.json` artifacts match the cleaned code without historical-declaration shims.

This removes repetitive offline origin/provenance code across 29 `origins.py` modules (9,472 LOC) and eliminates 6 unnecessary `catalogue_series.py` files while preserving every provider's source-specific catalogue semantics, provenance declarations, and runtime-import boundaries.

## Settled Decisions & Requirements

### 1. Shared `FieldConversion` Subclasses & Dunder Contract (P3-3)
- **Fix parameterized identity on `FieldConversion`:** `FieldConversion.__eq__`, `__hash__`, and `__repr__` in `src/rivretrieve/_internal/catalogue_origins.py` (`L95-105`) are `@final` and currently key only on `(type(self), self.name)`. Update them so parameterized shared conversion instances with distinct configurations cannot collide in equality, hashing, or repr output.
- **Preserve each migrated provider's existing `ConversionName`:** Committed `catalogue/croissant.json` artifacts embed `FieldConversion.name` verbatim in field descriptions, and `tests/test_catalogue_origin_certification.py` asserts rebuilt `croissant.json` matches committed artifacts—including for providers (`au_bom`, `de_pegelonline`, `si_arso`, `usgs_nwis`) not in the 14-provider republishing set. Shared `FieldConversion` classes must accept and preserve each migrated provider's existing `ConversionName` string so committed `croissant.json` stays unchanged for non-republished providers.
- **Consolidate generic provider-local conversions into `catalogue_origins.py`:** Replace the 11 generic subclasses across providers with shared typed conversions in `src/rivretrieve/_internal/catalogue_origins.py`:
  - **Projected-CRS transform (e.g. `PyprojCrsConversion` with cached `pyproj.Transformer`):** replace `dk_vanda.Utm32EtrsToWgs84Conversion`, `ee_est.EstonianLest97ToWgs84Conversion`, and `si_arso.D48GkToWgs84Conversion`, preserving each provider's null-handling and numeric/pair-validation semantics.
  - **Nullable numeric float (e.g. `NullableFloatConversion`):** replace `pe_senamhi.CoordinateConversion` (`None -> None`) and `usgs_nwis.OptionalCoordinateConversion` (blank string `"" -> None`).
  - **Constant / coordinate-presence / mapped CRS conversions:** replace `de_pegelonline.CrsFromCoordinatePresenceConversion`, `si_arso.D48GkCrsConversion`, `fi_syke.ConstantCrsConversion`, and `nl_rws.Etrs89CrsConversion` (and `au_bom.GeorefsystemToEpsgConversion` / `usgs_nwis.DatumToCrsConversion` where a shared mapping conversion reads cleanly without hiding `au_bom`'s `MGA Zone`/`AMG Zone` prefix rules or `usgs_nwis`'s native-column assertion).
- **Keep genuinely source-specific conversions provider-local:** Retain `cl_dga.ChileUnsignedDmsConversion` and `fr_hubeau.HydrometryCoordinateConversion` in their respective `origins.py` modules.
- **Update origin-certification tests:** Migrate direct imports of retired provider-local conversion classes in `tests/test_catalogue_origin_certification.py`, `tests/test_internal_catalogue_origins.py`, and `tests/test_au_bom_catalogue.py` (as applicable) to the shared conversions.

### 2. Per-Row `pyproj`, Origin Enforcement, and Stale `"catalogue-only"` Labels (P3-3)
- **Eliminate per-row `pyproj.Transformer.from_crs` calls:**
  - `dk_vanda/origins.py:64`: resolved by migrating `Utm32EtrsToWgs84Conversion` to the cached shared `PyprojCrsConversion`.
  - `fi_syke/generate_catalogue.py:154`: cache `Transformer.from_crs("EPSG:3067", "EPSG:4258", always_xy=True)` at module level (e.g. `@cache` / `@lru_cache`) instead of constructing it inside `_ertm_to_etrs89` on every row.
- **Consistent origin-gate enforcement:** Update `src/rivretrieve/_internal/providers/nl_rws/generate_catalogue.py:1024` (on `origin/main` at `639e12c3`) from `validate_catalogue_origins` + manual `FatalContractError` raise to `enforce_catalogue_origins(PROVIDER_ID, origins, native_table, stations)`, matching all other 28 providers.
- **Fix stale `"catalogue-only"` / `"CatalogueOnly"` labels:**
  - Update the 9 stale provider-capability transformation names in `origins.py` (`ar_ina`, `at_ehyd`, `be_wal`, `co_ideam`, `dk_vanda`, `ee_est`, `fi_syke`, `ie_opw`, `pe_senamhi`) to accurately describe their actual registered capabilities (`LiveStages`).
  - Fix the stale `# Same retained-evidence pointers catalogue_series.py uses -- fi_syke is / # CatalogueOnly during #756` comment in `src/rivretrieve/_internal/providers/fi_syke/series.py:106-108` (the stale module docstrings in `fi_syke/catalogue_series.py:1` and `nl_rws/catalogue_series.py:1` are removed when those files are deleted in Section 4).

### 3. Shared `selection.json` Acquisition-Provenance Helper (P3-3)
- **Two-layer provenance helper:**
  - Extract a declarative spec + shared builder (e.g. `build_selected_acquisition_provenance(spec, native_identity, recordings, *, acquisitions, source_bindings, statements=())`) for the **16 `selection.json`-driven providers** (`ar_ina`, `at_ehyd`, `au_bom`, `be_wal`, `bg_nimh`, `ch_foen`, `cl_dga`, `co_ideam`, `dk_vanda`, `ee_est`, `fi_syke`, `ie_opw`, `it_arpae`, `nl_rws`, `pe_senamhi`, `si_arso`).
  - Keep each provider's `build_acquisition_provenance(...)` entry point (preserving pinned `CATALOGUE_BUILD_DECLARATIONS` symbols) and keep every provider's issuer, required facts, `_CATALOGUE_SOURCE_FACTS`, optional withheld facts/absence markers, statement requirements, and transformation names explicitly declared in its `origins.py`.
  - Layer the builder over a small carrier-completion helper (e.g. `complete_carrier_fact_groups(...)`) that any of the remaining 13 bespoke providers sharing the same `station`/`product`/`station_product`/`provider` prefix loop (such as `de_pegelonline` or `uk_nrfa`) can also reuse where natural.
- **Do not migrate the 13 bespoke providers onto `selection.json`:** The other 13 providers (`ba_fhmzbih`, `br_ana`, `ca_eccc`, `cz_chmi`, `de_pegelonline`, `fr_hubeau`, `fr_hydroportail`, `lt_lhmt`, `no_nve`, `pl_imgw`, `th_thaiwater`, `uk_nrfa`, `usgs_nwis`) do not use `selection.json` in `verification-evidence` (6 hardcode pinned historical recordings/digests/statements in Python, 6 accept bespoke capture/ledger objects, and `usgs_nwis` maintains dual legacy + modern-with-legacy-reconciliation builders). Leave their input models and signatures explicit.

### 4. Remove 6 Redundant `catalogue_series.py` Modules (P3-4)
- **Delete the 6 redundant modules:** Remove `catalogue_series.py` for `ca_eccc`, `cl_dga`, `fi_syke`, `nl_rws`, `pl_imgw`, and `uk_nrfa`:
  - Move their offline catalogue source-description wiring into `generate_catalogue.py` / `series.py` (following the pattern used by the other 19 providers without `catalogue_series.py`).
  - Eliminate `fi_syke/catalogue_series.py`'s verbatim duplication of `fi_syke/series.py:_physical_facts` via 7 private imports by reusing a shared helper in `fi_syke/series.py`.
  - Remove the deleted `catalogue_series.py` entries from each of the 6 providers' `origins.CATALOGUE_BUILD_DECLARATIONS`—replacing them with the relocated source-description symbol in `generate_catalogue.py` / `series.py` where that symbol is not already declared—and update affected public-repo tests (`tests/test_cl_dga_catalogue.py`, `tests/test_fi_syke_module.py`, `tests/test_nl_rws_generate_catalogue.py`, `tests/test_nl_rws_series.py`, `tests/test_uk_nrfa_catalogue.py`, and any others referencing those modules).
- **Keep the 4 genuinely distinct modules:** Retain `catalogue_series.py` for `au_bom`, `br_ana`, `no_nve`, and `usgs_nwis`.
- **Preserve runtime-import boundaries:** Ensure `tests/test_provider_architecture_contracts.py` continues to pass (`declaration.py` and `series.py` must not transitively import maintainer-only catalogue modules `schemas`, `native`, `publication`, or `catalogue_origins`).

### 5. Clean Full Republishing via `verification-evidence` (14 Providers)
- **Republish all 14 affected packaged catalogues:** Regenerate packaged catalogues through the private `verification-evidence` coordinator per `docs/maintenance/evidence.md` for:
  - The **6** providers losing `catalogue_series.py`: `ca_eccc`, `cl_dga`, `fi_syke`, `nl_rws`, `pl_imgw`, `uk_nrfa`.
  - The **8** additional providers receiving the stale `"catalogue-only"` label fix: `ar_ina`, `at_ehyd`, `be_wal`, `co_ideam`, `dk_vanda`, `ee_est`, `ie_opw`, `pe_senamhi`.
- **No historical shims:** `tests/_provenance.py:257` verifies committed `catalogue/provenance.json` declarations against `origins.CATALOGUE_BUILD_DECLARATIONS` verbatim. Republishing all 14 ensures zero committed `catalogue/provenance.json` artifacts retain deleted `catalogue_series.py` declarations or stale `"catalogue-only"` capability strings, with no historical-declaration shims in `tests/_provenance.py`.
- **Cross-repository test alignment:** Update any tests in `verification-evidence` that directly import any of the 6 deleted `catalogue_series.py` modules on the reviewed archive revision used for republishing.

## Explicit Exclusions & Constraints

- **No runtime observation changes:** Do not alter live observation fetchers/parsers, `BulkStore` engines, or public runtime APIs.
- **No `selection.json` migration for the 13 bespoke providers:** Keep their existing provenance input models and archive bindings unchanged.
- **Evidence & privacy boundaries:** Follow `docs/maintenance/evidence.md` for all `verification-evidence` coordinator runs; review exact revisions of both repositories before execution, and keep controlled material and credentials out of public repositories, logs, caches, artifacts, and distribution packages.

## Evidence of Success

- Source-independent checks pass: `uv run --frozen pytest --logic-only`, `uv run --frozen ruff check`, `uv run --frozen ruff format --check`, and `uv run --frozen ty check src`.
- Unit tests verify:
  - Parameterized `FieldConversion` subclasses with different configurations compare unequal, hash distinctly, and render distinguishing `repr()` strings; identical configurations compare equal and share hash.
  - Shared projected-CRS, nullable-float, and CRS conversions preserve every migrated provider's existing `ConversionName`, null, blank-string, type-error, and pair-validation behavior, and reuse cached `pyproj.Transformer` instances.
  - The shared `selection.json` acquisition-provenance helper enforces direct source-binding validation, required-fact checks, statement requirements, withheld-fact absence markers, and carrier-group completion.
  - `tests/test_provider_architecture_contracts.py` passes with all 6 redundant `catalogue_series.py` modules removed.
- All 14 affected packaged catalogues are cleanly republished through `verification-evidence`, `catalogue/provenance.json` contains zero references to the 6 deleted `catalogue_series.py` modules and zero stale `"catalogue-only"` / `"CatalogueOnly"` capability transformation names, `tests/_provenance.py` requires no historical-declaration shims, and `verification-evidence` coordinator checks pass.

## Material Risks & Coordination Notes

- **Cross-repo sequencing:** Before running the `verification-evidence` coordinator to republish the 14 packaged catalogues, check `verification-evidence` for any source tests importing the 6 deleted `catalogue_series.py` modules and update them on the reviewed archive revision.

## Open to Implementation

- Exact module placement, dataclass/helper names, and parameter signatures for the shared provenance helper and shared `FieldConversion` subclasses.
- Whether `au_bom.GeorefsystemToEpsgConversion` and `usgs_nwis.DatumToCrsConversion` collapse into a shared mapping conversion or remain thin provider-local wrappers if their prefix/column rules read more clearly locally.
- Exact wiring inside each of the 6 refactored `generate_catalogue.py` / `series.py` pairs after removing `catalogue_series.py`.
