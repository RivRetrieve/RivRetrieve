# Station Metadata Cutover: Migrate All 31 Built-In Providers to v4 and Retire Legacy `review.json`

- **Associated issue:** [RivRetrieve/RivRetrieve#1426](https://github.com/RivRetrieve/RivRetrieve/issues/1426)
- **Program:** [RivRetrieve/RivRetrieve#1423](https://github.com/RivRetrieve/RivRetrieve/issues/1423) (follows completed `#1424` and `#1425`)
- **Verified baselines:**
  - `RivRetrieve` on `main` at `b2d9f50a462a2a82c0ea784fa5e93f8b0014665b` (31 built-in providers in `BUILTIN_PROVIDER_IDS`, v4 core runtime/publication contract merged in `#1424`, temporary v3 compatibility shim active)
  - `verification-evidence` on `main` at `a281496163cf8986824d5f3202e3bfae15eb6b62` (all 31 built-in `declarations/<provider>/station_metadata.json` v4 declarations authored and verified in `#1425`, legacy `declarations/station_metadata/review.json` and v3 parity transition guard retained temporarily for `#1426`)
- **Completion statement:** Implementing and verifying this vision completes `#1426` and unblocks `#1427` (documentation refresh) and `#1428`–`#1432` (Phase 3 metadata audit waves and Phase 4 in-flight port alignment). Publishing this vision leaves `#1426` open.

## Problem and Desired Outcome

With `#1424` and `#1425` merged, RivRetrieve has both the v4 station metadata engine (`CATALOGUE_FORMAT_VERSION = 4`, shared 10-column core + typed verbatim native extra columns, `metadata_fields.json`, Croissant v4 list/scalar descriptors) and 31 schema-validated per-provider review declarations (`verification-evidence/declarations/<provider>/station_metadata.json`). However, all 31 built-in providers on `RivRetrieve@main` are still running through temporary v3 compatibility bridges:

1. **All 31 built-in providers remain on v3 declarations and packaged v3 catalogues.** Every provider's `origins.py` still declares legacy `MetadataField` tuples, the 7 custom `station_metadata.py` modules still emit 14-column EAV v3 frames, and all 31 packaged catalogues still ship `format.json` version `3` (with 19 providers still binding legacy `declarations/station_metadata/review.json` in their `provenance.json`).
2. **Temporary v3 shims and transition guards remain active in both repositories.** `RivRetrieve` carries `src/rivretrieve/_internal/catalogues/_metadata_v3_shim.py`, relaxed `{3, 4}` format-version validation, v3 publication/descriptor branches, and a v3 transition guard in `tests/test_station_metadata.py`; `verification-evidence` still retains legacy `declarations/station_metadata/review.json`, its `DeclarationBinding` and `verify.py` cohort trigger, and `_verify_v3_transition_parity` in `archive/station_metadata_review.py`.
3. **Downstream scripts still rely on v3 `support_fact` role encoding.** `docs/scripts/metadata_fields.py` (run unconditionally by `docs/hooks.py` and checked in CI with `--check`) and `docs/scripts/generate_station_catalogue.py` classify `core_column=None` fields by parsing v3's `metadata.<role>.<field>` `support_fact`. Once providers switch to v4 (`metadata.<field>` or `metadata.<scope>.<field>`), all 15 `core_column=None` fields across 7 providers would silently disappear from the generated table in `docs/station-metadata.md` unless updated.

**Desired outcome:** Cut all 31 built-in providers over onto the v4 station metadata contract and uniform per-provider `declarations/<provider>/station_metadata.json` declarations in a single offline catalogue/provenance rebuild pass, delete all temporary v3 shims and transition guards across both repositories, retire `verification-evidence/declarations/station_metadata/review.json`, and update downstream scripts and test suites so `main` is 100% on `CATALOGUE_FORMAT_VERSION = 4` with zero double rebuilds.

## Verified Repository Facts

### Built-in provider inventory (`RivRetrieve@b2d9f50a` & `verification-evidence@a281496`)

- **31 built-in providers** in `BUILTIN_PROVIDER_IDS`, all 31 registered in `verification-evidence/archive/test_bindings.py`, `inventory/collections.json`, and `declarations/<provider>/station_metadata.json`:
  - **19 providers currently referencing `declarations/station_metadata/review.json` in `catalogue/provenance.json`:** `ar_ina`, `au_bom`, `ba_fhmzbih`, `br_ana`, `ca_eccc`, `ch_foen`, `cl_dga`, `cz_chmi`, `de_pegelonline`, `fi_syke`, `fr_hubeau`, `fr_hydroportail`, `lt_lhmt`, `nl_rws`, `no_nve`, `pl_imgw`, `th_thaiwater`, `uk_nrfa`, `usgs_nwis`.
  - **12 providers without `review.json` in `catalogue/provenance.json`:** `at_ehyd`, `be_wal`, `bg_nimh`, `co_ideam`, `dk_vanda`, `ee_est`, `ie_opw`, `it_arpae`, `it_bolzano`, `it_piemonte`, `pe_senamhi`, `si_arso`.
  - **7 custom `station_metadata.py` modules:** `at_ehyd`, `ch_foen`, `fr_hubeau` (plus `fr_hubeau/rebuild_catalogue.py`), `pe_senamhi`, `pl_imgw`, `si_arso`, `usgs_nwis`. The remaining 24 providers use the shared builder in `src/rivretrieve/_internal/catalogues/station_metadata.py`.
  - **2 zero-field providers:** `fr_hydroportail`, `th_thaiwater` (`STATION_METADATA_FIELDS = ()`).
  - **7 providers already exposing `core_column=None` extra columns under the settled `#1425` baseline (15 fields total):**
    - `br_ana`: `Area_Drenagem` (`String`), `Altitude` (`String`)
    - `ca_eccc`: `DRAINAGE_AREA_EFFECT` (`Float64`, `km2`)
    - `co_ideam`: `Altitud` (`String`, scope `catalogo_estaciones`)
    - `de_pegelonline`: `shortname` (`String`), `water_shortname` (`String`)
    - `fr_hubeau`: `altitude`, `superficie_topo`, `superficie_reelle` (`Float64`, scope `temperature/station`); `altitude_site` (`Float64`) and `code_systeme_alti_site` (`Int64`, scope `hydrometrie/referentiel/sites`)
    - `no_nve`: `drainageBasinAreaNorway`, `transferAreaIn`, `transferAreaOut` (`Float64`, `km2`)
    - `usgs_nwis`: `contrib_drain_area_va` (`String`, `sq mi`)
  - **4 partial-coverage multi-source providers:** `at_ehyd`, `ch_foen`, `fr_hubeau`, `usgs_nwis`. Note that `verification-evidence/declarations/usgs_nwis/station_metadata.json` currently sets `source_scope: null` on all 4 USGS fields, whereas `#1424` settled assigning explicit modern/legacy scope labels to `usgs_nwis` during `#1426` so `include_source_scopes=True` emits `source_scopes: List(String)`.
  - **7 unmerged in-flight ports on `verification-evidence@a281496`:** `de_bayern`, `de_niwis`, `de_rlp`, `ie_epa`, `il_iwa`, `is_imo`, `uk_ea`. Their `declarations/<provider>/catalogue.json` blocks remain untouched until `#1432`; `tests/test_de_bayern_catalogue_evidence.py` and `tests/test_de_niwis_catalogue_evidence.py` currently read `declarations/station_metadata/review.json`.

### Key touchpoints across both repositories

- **`RivRetrieve`:**
  - Core shim and v3 branches to remove: `src/rivretrieve/_internal/catalogues/_metadata_v3_shim.py`, plus v3 imports/branches in `src/rivretrieve/_internal/catalogues/` (`artifact.py`, `descriptor.py`, `publication.py`, `station_metadata.py`), `src/rivretrieve/_internal/discovery.py`, and `src/rivretrieve/_internal/station_metadata.py`.
  - Providers: all 31 `src/rivretrieve/_internal/providers/<provider>/origins.py`, `generate_catalogue.py` (where touching metadata/declarations), the 7 custom `station_metadata.py` modules + `fr_hubeau/rebuild_catalogue.py`, and all 31 packaged `catalogue/` directories (`format.json`, `station_metadata.parquet`, `metadata_fields.json`, `croissant.json`, `provenance.json`, `provenance_facts.parquet`).
  - Downstream scripts and generated docs table: `docs/scripts/metadata_fields.py`, the marked `fields-by-provider` table in `docs/station-metadata.md`, and `docs/scripts/generate_station_catalogue.py`.
  - Tests & fixtures (including): `tests/_provenance.py`, `tests/test_packaging_carries_catalogues.py`, `tests/test_station_metadata.py` (including removing the temporary v3 transition guard), `tests/test_station_metadata_v4.py`, `tests/test_station_metadata_areas.py`, `tests/test_catalogue_descriptor.py`, `tests/test_catalogue_build_provenance.py`, `tests/test_catalogue_publication.py`, `tests/test_catalogue_evidence.py`, `tests/test_catalogue_origin_certification.py`, `tests/test_catalogue_lazy_pushdown.py`, `tests/test_catalogue_source_encoding.py`, `tests/test_internal_packaged_catalogue_artifact.py`, `tests/test_usgs_artifact_boundaries.py`, `tests/test_ar_ina_catalogue.py`, `tests/test_be_wal_catalogue.py`, `tests/test_ch_foen_station_metadata.py`, `tests/test_cl_dga_catalogue.py`, `tests/test_co_ideam_catalogue.py`, `tests/test_de_pegelonline_catalogue_publication.py`, `tests/test_de_pegelonline_generate_catalogue.py`, `tests/test_ee_est_catalogue.py`, `tests/test_fr_hubeau_station_metadata.py`, `tests/test_ie_opw_catalogue.py`, `tests/test_pl_imgw_station_metadata.py`, `tests/test_uk_nrfa_catalogue.py`, `tests/test_usgs_station_metadata.py`, and `tests/fixtures/usgs_registered_baseline.json`.
  - Maintainer note alignment: remove the temporary `review.json` transition caveat in `docs/maintenance/evidence.md` once retired (leaving the full documentation rewrite to `#1427`).
- **`verification-evidence`:**
  - `declarations/station_metadata/review.json` (delete).
  - `declarations/usgs_nwis/station_metadata.json` (add explicit modern/legacy `source_scope` labels aligned with `usgs_nwis/origins.py`).
  - `archive/station_metadata_review.py` (remove `_verify_v3_transition_parity` and `v3_field_type`), `archive/test_bindings.py` (remove legacy `review.json` `DeclarationBinding`), `verify.py` (remove legacy `review.json` cohort trigger).
  - `tests/source/test_station_metadata_sources.py` (enforce pure v4 `StationMetadataField` parity with no `v3_field_type` fallback), `tests/test_station_metadata_review.py`, `tests/test_verify.py`, `tests/test_de_bayern_catalogue_evidence.py`, `tests/test_de_niwis_catalogue_evidence.py`.
  - Concise contract cleanup in `docs/station-metadata-review.md` and `README.md` (removing temporary `review.json` retention notes).

## Settled Decisions

### 1. Pure baseline cutover (no brand-new upstream fields)

- **Supersedes `#1426`'s tentative `uk_nrfa`/`dk_vanda` extra-field pilot bullet:** Preserve strictly the existing reviewed fields already authored across all 31 `verification-evidence/declarations/<provider>/station_metadata.json` files. Do **not** add brand-new upstream fields in `#1426`.
- **Rationale:** Even with zero net-new fields, 7 built-in providers (`br_ana`, `ca_eccc`, `co_ideam`, `de_pegelonline`, `fr_hubeau`, `no_nve`, `usgs_nwis`) already validate `core_column=None` typed extra columns end-to-end across `station_metadata.parquet`, `metadata_fields.json`, `croissant.json`, `rr.metadata(..., extra=True)`, and `rr.metadata_by_provider(...)` (covering `String`, `Float64`, `Int64`, plus `List(String)` via `source_scopes`). Meanwhile, `uk_nrfa` has an explicit disclosure boundary restricting it to its currently approved projection rather than an unconditional licence grant. Keeping `#1426` purely mechanical avoids scope creep and leaves net-new upstream field audits (`dk_vanda`, `uk_nrfa`, etc.) to Phase 3 (`#1428`–`#1431`).

### 2. Provider cutover, `source_scopes`, and single-pass offline rebuild

- Migrate all 31 providers' `origins.py` from `MetadataField` to v4 `StationMetadataField` (+ `QuantityParseRule` where declared in `#1425`), matching their `verification-evidence/declarations/<provider>/station_metadata.json` entries verbatim.
- Migrate all 7 custom `station_metadata.py` modules (`at_ehyd`, `ch_foen`, `fr_hubeau` + `rebuild_catalogue.py`, `pe_senamhi`, `pl_imgw`, `si_arso`, `usgs_nwis`) onto v4 `build_station_metadata_v4` / `merge_scoped_station_metadata` (note that `fr_hubeau` `hydrometrie/referentiel/sites` exposes `code_systeme_alti_site` as a standalone `core_column=None` `Int64` field alongside `altitude_site` per `#1425`, while `hydrometrie/referentiel/stations` keeps `altitude_ref_alti_station` with `datum_field="code_systeme_alti_site"`, `datum_dtype="Int64"`).
- Enable per-station `source_scopes: List(String)` (`include_source_scopes=True`) on the 4 partial-coverage multi-source providers (`at_ehyd`, `ch_foen`, `fr_hubeau`, and `usgs_nwis`). Assign explicit modern/legacy `source_scope` labels to `usgs_nwis` in both `usgs_nwis/origins.py` and `verification-evidence/declarations/usgs_nwis/station_metadata.json` so `usgs_nwis`'s `source_scopes` column cleanly distinguishes sub-source absence from `source_null`.
- Switch all 31 providers' catalogue build declaration bindings and rebuilt `provenance.json` to `declarations/<provider>/station_metadata.json` (eliminating all 19 legacy `declarations/station_metadata/review.json` references in a single rebuild pass).
- Rebuild all 31 packaged v4 catalogues strictly offline from verified `verification-evidence` retained inputs — no live network fetches and no synthetic substitutions for original evidence.

### 3. Complete shim and legacy `review.json` retirement

- **In `RivRetrieve`:** Delete `src/rivretrieve/_internal/catalogues/_metadata_v3_shim.py` and all legacy v3 exports/symbols (`MetadataField`, `SOURCE_METADATA_SCHEMA`, `STATION_METADATA_SCHEMA`, v3 `build_station_metadata`, `merge_scoped_metadata`, `validate_metadata_fields`, `SUPPORTED_FORMAT_VERSIONS`). Restore strict `format_version == CATALOGUE_FORMAT_VERSION` (`4`) enforcement in `artifact.py` and `discovery.py`, remove v3 publication and Croissant descriptor branches, and delete the temporary v3 transition guard in `tests/test_station_metadata.py`.
- **In `verification-evidence`:** Delete `declarations/station_metadata/review.json`, remove its `DeclarationBinding` and `verify.py` cohort trigger, remove `_verify_v3_transition_parity` and `v3_field_type` so `test_station_metadata_sources.py` enforces pure v4 `StationMetadataField` parity across all `BUILTIN_PROVIDER_IDS`, and decouple `tests/test_de_bayern_catalogue_evidence.py` and `tests/test_de_niwis_catalogue_evidence.py` from `review.json` while leaving all 7 unmerged in-flight ports' `declarations/<provider>/catalogue.json` blocks untouched for `#1432`.

### 4. Downstream scripts and generated docs table

- **`docs/scripts/metadata_fields.py` (and generated table in `docs/station-metadata.md`):** Keep the 4 shared-core columns (`Station name`, `Water body`, `Drainage area`, `Elevation`) and add a **5th `Extra fields` column** listing all `core_column=None` provider columns (excluding internal `source_scopes`) verbatim with their declared `source_unit` where present. Regenerate the marked `fields-by-provider` table in `docs/station-metadata.md` via `--write` so `--check` and `docs/hooks.py` pass with zero silently dropped fields across the `#1426` → `#1427` window.
- **`docs/scripts/generate_station_catalogue.py`:** Drop the legacy v3 `support_fact.startswith("metadata.water_body_name.")` fallback and rely cleanly on v4 `rr.metadata_fields()` (`core_column == "water_body_name"`).
- Update test suites across both repositories to enforce pure v4 contracts (catalogue schema, `metadata_fields.json`, Croissant `mlcroissant` + RDF validation, Profile 3 provenance, wheel packaging, and cross-repo source parity).

## Scope Boundaries and Exclusions

- **In scope (`#1426`):**
  - Porting all 31 built-in providers' `origins.py`, `generate_catalogue.py` declaration bindings, 7 custom `station_metadata.py` modules (+ `fr_hubeau/rebuild_catalogue.py`), and rebuilding all 31 packaged v4 catalogues + provenance offline from `verification-evidence`.
  - Adding explicit modern/legacy `source_scope` labels to `usgs_nwis` in `verification-evidence` and `RivRetrieve`, and enabling `source_scopes` on partial-coverage multi-source providers.
  - Deleting `_metadata_v3_shim.py`, all v3 runtime/publication/descriptor/test compatibility shims in `RivRetrieve`, and retiring `declarations/station_metadata/review.json` + v3 parity transition code in `verification-evidence` (decoupling `de_bayern` / `de_niwis` tests from `review.json` while keeping in-flight `catalogue.json` blocks intact).
  - Updating `docs/scripts/metadata_fields.py` (5th `Extra fields` column + regenerated `docs/station-metadata.md` table), `docs/scripts/generate_station_catalogue.py`, brief stale `review.json` transition notes in `docs/maintenance/evidence.md` / `verification-evidence` docs, and all affected tests.
- **Out of scope (owned by sibling Efforts):**
  - `#1427` — full user/maintainer narrative documentation rewrite (`docs/station-metadata.md`, `docs/maintenance/provider-ports.md`, `docs/architecture.md`) and long-term provider-column documentation policy.
  - `#1428`–`#1431` — full 31-provider station-metadata audit waves adding net-new extra columns (including `dk_vanda`, `uk_nrfa`, etc.).
  - `#1432` — verifying and aligning the 7 paused in-flight colleague provider-port branches (`de_bayern`, `de_niwis`, `de_rlp`, `ie_epa`, `il_iwa`, `is_imo`, `uk_ea`) against v4.

## Hard Constraints and Material Risks

- **Source fidelity:** Preserve source facts, values, units, datums, blanks, placeholders (`"ND"`, ARSO `88888.88`/`99999.99`), nulls, unknowns, and `STATION_METADATA_NOTICE` verbatim. Never invent translations, units, datums, or disclosure grants.
- **Evidence security and archive immutability:** Keep controlled source bodies, private paths, and credentials out of `RivRetrieve`, logs, caches, artifacts, and wheel distributions. Never delete historical archive collections, manifests, or acceptance records.
- **Two-repo landing order (key operational risk):** Neither `RivRetrieve@main` nor `verification-evidence@main` may be broken between merges. Because `usgs_nwis`'s explicit `source_scope` labels update `verification-evidence/declarations/usgs_nwis/station_metadata.json`, rebuilt `RivRetrieve` `provenance.json` files must pin a committed `verification-evidence` revision, and `verification-evidence/tests/source/test_station_metadata_sources.py` currently reads `station_metadata_mod.MetadataField` unconditionally while `_verify_v3_transition_parity` keys strictly on `(source_scope, source_field)`, coordinate the sequence cleanly:
  1. Land a pre-cutover `verification-evidence` PR that updates `declarations/usgs_nwis/station_metadata.json` with its explicit `source_scope` labels, guards `getattr(station_metadata_mod, "MetadataField", None)` in `tests/source/test_station_metadata_sources.py` (so `verification-evidence@main` stays green the moment `RivRetrieve` deletes `MetadataField`), and adds a bounded transition allowance in `_verify_v3_transition_parity` for `usgs_nwis`'s `None` → labeled-scope transition (so `verification-evidence@main` stays green against pre-cutover `RivRetrieve@main`).
  2. Rebuild all 31 `RivRetrieve` catalogues against that exact reviewed `verification-evidence` revision, delete all `RivRetrieve` v3 shims, and merge the `RivRetrieve` cutover PR to `main`.
  3. Merge the `verification-evidence` retirement PR deleting `declarations/station_metadata/review.json`, its binding/trigger, and `_verify_v3_transition_parity` / `v3_field_type` (verified directly against merged `RivRetrieve@main`).
- **Negative typecheck fixture:** Do not modify or suppress `tests/typecheck/nominal_window_misuse.py`.

## Open to Implementation

- Exact `usgs_nwis` scope-label names and partitioning (e.g., two scopes covering modern monitoring locations vs. legacy sitefile, or a third USGS-only elevation scope so non-USGS `alt_va` exclusion is also separated in `source_scopes`, plus how per-field conflict omissions interact with `source_scopes`), and whether `pe_senamhi` (whose `phisis_detail` `waterBody` covers a subset of stations) and disjoint multi-scope providers (`si_arso`, `it_bolzano`) also emit `source_scopes` (`include_source_scopes=True`) or omit it.
- Internal helper/batch orchestration used to run the 31-provider offline rebuild from `verification-evidence` and verify every provider's `format.json`, `station_metadata.parquet`, `metadata_fields.json`, `croissant.json`, and `provenance.json`.
- Exact refactoring of unit tests that previously constructed synthetic v3 EAV frames (migrating their assertions to v4 `StationMetadataField` / wide tables while preserving coverage of every invariant).

## Externally Observable Evidence of Success

1. **100% v4 packaged catalogues across all 31 built-in providers:** Every provider in `BUILTIN_PROVIDER_IDS` ships `format.json` with `catalogue_format_version == 4`, wide `station_metadata.parquet`, `metadata_fields.json`, valid v4 `croissant.json`, and `provenance.json` referencing `declarations/<provider>/station_metadata.json` (zero references to `declarations/station_metadata/review.json` across `src/`).
2. **Real v4 core + extra API behavior across all 31 providers:**
   - `rr.metadata(rr.find())` returns the 10-column shared core table across all 31 providers (preserving primary names such as `de_pegelonline` `longname` natively without the v3 shim, converting known units such as `usgs_nwis` `sq mi` → `km2` and `feet` → `m`, keeping unknown-unit/conflicting fields `null` in core).
   - `rr.metadata(..., extra=True)` and `rr.metadata_by_provider(...)` expose typed verbatim extra columns across all 7 `core_column=None` providers (`br_ana`, `ca_eccc`, `co_ideam`, `de_pegelonline`, `fr_hubeau`, `no_nve`, `usgs_nwis`) and `source_scopes: List(String)` on the 4 partial-coverage multi-source providers (`at_ehyd`, `ch_foen`, `fr_hubeau`, `usgs_nwis`).
   - `rr.metadata_fields()` returns exact v4 catalog rows for every built-in provider with zero v3 fallback paths.
3. **Zero v3 shims or legacy `review.json` remaining on `main`:**
   - `src/rivretrieve/_internal/catalogues/_metadata_v3_shim.py` and legacy `MetadataField` / `SOURCE_METADATA_SCHEMA` / `STATION_METADATA_SCHEMA` are deleted; `artifact.py` and `discovery.py` strictly reject any `catalogue_format_version != 4`.
   - `verification-evidence/declarations/station_metadata/review.json`, its `DeclarationBinding` / `verify.py` trigger, and `_verify_v3_transition_parity` are removed; the 7 in-flight ports' `declarations/<provider>/catalogue.json` blocks remain intact and `verification-evidence` tests pass cleanly.
4. **Downstream scripts and generated docs table aligned:**
   - `uv run python docs/scripts/metadata_fields.py --check` passes with the updated 5-column table (`Station name | Water body | Drainage area | Elevation | Extra fields`) committed in `docs/station-metadata.md`.
   - `docs/scripts/generate_station_catalogue.py` runs cleanly against the v4 catalogues without v3 `support_fact` fallbacks.
5. **Full verification green on both repositories' actual `origin/main`:**
   - **`RivRetrieve`:** `uv run --frozen pytest --logic-only`, `uv run --frozen ruff format --check`, `uv run --frozen ruff check`, `uv run --frozen ty check src`, `uv run --frozen python docs/scripts/metadata_fields.py --check`, `uv run --frozen python scripts/generate_reference.py --check`, plus packaging/wheel and Croissant (`mlcroissant` + RDF) tests.
   - **`verification-evidence`:** `uv run --isolated --frozen python -B -m pytest -q` and cross-repo `tests/source/test_station_metadata_sources.py` (31 dynamically collected built-in providers passing pure v4 parity against merged `RivRetrieve@origin/main`).
