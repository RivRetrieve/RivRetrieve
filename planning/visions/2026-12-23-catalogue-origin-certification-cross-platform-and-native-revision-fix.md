# Catalogue origin certification: cross-platform `pyproj` tolerance and fixed `native_table.revision`

Associated issue: https://github.com/RivRetrieve/RivRetrieve/issues/1201.
Implementing this vision completes that issue.

Target `main` as the base branch for implementation PRs (with a companion declaration PR in `RivRetrieve/verification-evidence` targeting `main`).

## Desired outcome

Make the all-provider run of `tests/test_catalogue_origin_certification.py` pass strictly for every built-in provider at any newer `verification-evidence` revision and across supported platforms (including Linux x86_64 and macOS arm64), without test-side provenance carve-outs.

When `#1201` was opened on 2026-12-02, the whole-file run failed on 7 tests for four distinct reasons plus one archive-side mismatch. Most of those failures have since been resolved on `main` and `verification-evidence`, leaving **two real root-cause bugs** (plus one minor test coverage omission):

1. **Five providers violate `NativeTableIdentity`'s contract by writing the current archive run's commit (`native_member.archive_revision`) as `native_table.revision`**, instead of the fixed producer `RivRetrieve` commit that built `native.parquet`. Today, `tests/test_catalogue_origin_certification.py` masks this with an explicit revision-overwriting carve-out.
2. **Cross-platform `pyproj` floating-point rounding (`~1.4e-14°`, ~1 nanometer, 1–2 ULPs between Linux x86_64 and macOS arm64 `libm`/PROJ builds) fails bit-for-bit comparisons** in both `tests/_catalogue.py` (`assert_catalogue_file_equivalent(..., check_exact=True)` on `stations.parquet`) and `fi_syke`'s native-table reconstruction parity check (`fi_syke/generate_catalogue.py:433`).

Fixing both root causes restores contract uniformity across all 43 built-in providers, removes the provenance test carve-out, and prevents cross-platform certification failures across all `pyproj`-projected providers.

## Repository facts established during discovery

Verified at `RivRetrieve` `main` (`85f0a20c`) and `verification-evidence` `origin/main` (`ff3412e`):

### Items from `#1201` already resolved (no further work needed)

- **Item 4 (stale `jp_mlit` receipt expectations):** Removed from `tests/test_catalogue_origin_certification.py` in `d1b85248` and `5501ede6`; `ie_epa` is tracked via `in_progress_port_evidence`, and `test_receipt_capture_digest` checks implemented providers only.
- **Related (`si_arso` archive test calling `decode_source_descriptions`):** Fixed in `verification-evidence` `origin/main` (`tests/source/test_si_arso_catalogue.py:47` calls `decode_source_descriptions_parquet`).
- **Item 3 (`usgs_nwis` `source_series.parquet` identical rows, different compressed bytes):** Fixed in `#1606` (`ef95229b`), which replaced raw byte comparison for `.parquet` files with Polars `assert_frame_equal(...)` in `tests/_catalogue.py` (`assert_catalogue_file_equivalent`) and stopped comparing `.parquet` `sha256`/`contentSize` across builds in `catalogue_content_without_build_identity` while still verifying on-disk `croissant.json` digests (`verify_croissant_distribution_digests`).

### Remaining bug 1: `NativeTableIdentity.revision` across all 43 built-in providers

- **Contract (`src/rivretrieve/_internal/acquisition_provenance.py:869-875`):** `NativeTableIdentity` documents that for retained derived inputs (`location_kind="retained"`), `revision` *"identifies the producer rather than a repository commit containing the bytes. Archive membership remains in the adopted build inputs."* Archive source tests (e.g., `tests/source/test_ar_ina_catalogue.py:247`, `tests/source/test_swiss_metadata_baseline.py:68`) assert that `selection["native_revision"]` equals the producer `RivRetrieve` commit.
- **38 of 43 built-in providers follow this contract:**
  - 26 read a fixed `selection["native_revision"]` from `maintenance/catalogue/<provider>/official/selection.json`.
  - 12 use other fixed, run-independent revision sources: 10 define `NATIVE_TABLE_REVISION` / `HISTORICAL_NATIVE_TABLE_REVISION` in `origins.py` (with `fr_hubeau`'s rebuild path using `native_capture.json` / `rebuild_catalogue.py --revision`), `fr_hydroportail` takes `--native-revision`, and `br_ana` reads `capture.native_table` from `tests/test_data/br_ana_inventory/capture.json`.
- **5 holdout providers still set `NativeTableIdentity.revision = native_member.archive_revision`** (the current `verification-evidence` checkout commit passed by `verify.py`):
  - `au_bom` (`src/rivretrieve/_internal/providers/au_bom/generate_catalogue.py:409`) — already has `maintenance/catalogue/au_bom/official/catalogue.json` in `verification-evidence` (currently lacks `"native_revision"`). Committed native collection: `au_bom-catalogue-native-2026-12-21-v1`.
  - `fi_syke` (`src/rivretrieve/_internal/providers/fi_syke/generate_catalogue.py:440`) — already has `maintenance/catalogue/fi_syke/official/catalogue.json` in `verification-evidence` (currently lacks `"native_revision"`). Committed native collection: `fi_syke-catalogue-native-2026-12-21-v1`.
  - `de_pegelonline` (`src/rivretrieve/_internal/providers/de_pegelonline/generate_catalogue.py:629`) — no `selection.json`/`catalogue.json`; stores attested build constants in Python. Committed native collection: `de_pegelonline-catalogue-2026-11-30-v1`.
  - `nl_rws` (`src/rivretrieve/_internal/providers/nl_rws/generate_catalogue.py:1186`) — no `selection.json`/`catalogue.json`; stores attested build constants in Python. Committed native collection: `nl_rws-catalogue-filter-2026-12-01-v2`.
  - `lv_lvgmc` (`src/rivretrieve/_internal/providers/lv_lvgmc/generate_catalogue.py:538`) — no `selection.json`/`catalogue.json`; stores attested build constants in Python. Committed native collection: `lv_lvgmc-catalogue-2026-12-18-v1`.
- **Test-side carve-out (`tests/test_catalogue_origin_certification.py:2413-2423`):** Added in `#1263` (`639e12c3`), it overwrites `rebuilt_native["revision"] = committed_native["revision"]` whenever `rebuilt_native["revision"] == catalogue_input_receipt.archive_code_revision`, masking the contract violation.

### Remaining bug 2: cross-platform `pyproj` float ULP drift vs. bit-for-bit equality

- **Test-side (`tests/_catalogue.py:62-82`):** `assert_catalogue_file_equivalent` compares all `.parquet` files with `assert_frame_equal(..., check_row_order=True, check_column_order=True, check_dtypes=True, check_exact=True)`.
- **8 built-in providers execute `pyproj` during `build_catalogue()` when producing `stations.parquet`:**
  - 7 via `PyprojCrsConversion` in `origins.py`: `de_rlp`, `dk_vanda`, `ee_est`, `es_aca`, `es_cedex`, `il_iwa`, `si_arso`.
  - 1 via `SirMixedCoordinateConversion` (using `_pyproj_transformer`) in `origins.py`: `it_sir`.
- **Generator-side native parity checks (`fi_syke` and `it_bolzano`):**
  - `src/rivretrieve/_internal/providers/fi_syke/generate_catalogue.py:433` recomputes unrounded `pyproj` `latitude_etrs89` and `longitude_etrs89` in `station_native_table()` (`EPSG:3067 -> EPSG:4258`) and compares `if not native.data.equals(retained_native.data): raise FatalContractError(...)`. Across platforms, 1-ULP drift crashes `read_catalogue_sources()` before `build_catalogue()` runs. Additionally, line 455 currently returns the locally recomputed `native` rather than `retained_native` (unlike `it_bolzano`, `de_pegelonline`, `lv_lvgmc`, `ar_ina`, `be_wal`, and `si_arso`), which would also propagate 1-ULP drift into `fi_syke`'s `stations.parquet` relative to the SHA-256-attested retained `native.parquet`.
  - `src/rivretrieve/_internal/providers/it_bolzano/generate_catalogue.py:291-292,707,732` rounds WFS `pyproj` coordinates to 8 decimal places (`round(float(lat/lon), 8)`) and returns `retained_native` (`line 732`). Because `build_catalogue()` never runs `pyproj`, `it_bolzano`'s `stations.parquet` copies persisted floats verbatim (`check_exact=True`), and on 8-decimal-rounded floats in `native.parquet` a `1e-12` tolerance is a mathematical no-op (rounded values either match exactly or differ by `>= 1e-8` at a `.xxxxxxxx5` midpoint).
  - All other `pyproj` providers (`de_rlp`, `dk_vanda`, `ee_est`, `es_aca`, `es_cedex`, `il_iwa`, `it_piemonte`, `it_sir`, `si_arso`) do not store `pyproj`-computed floats in `native.parquet`.
- **`station_metadata.parquet`:** Audited across all 11 `pyproj`-using providers; none store `pyproj`-computed coordinate floats in `station_metadata.parquet`, so `station_metadata.parquet` must remain strictly `check_exact=True`.
- `ee_est/catalogue/stations.parquet` stopped failing on macOS arm64 only because `#1263` rebuilt it on macOS arm64; the cross-platform bug remains live whenever certification runs on a different OS/CPU than the machine that last built any `pyproj` catalogue.

### Minor test hygiene omission

- `_adapter` handles 26 `selection.json` providers (`tests/test_catalogue_origin_certification.py:136-187`), whereas the parametrize list of `test_selected_source_adapter_passes_explicit_source_selection` (`tests/test_catalogue_origin_certification.py:320-348`) has 24—omitting `"dk_vanda"` (`line 142`) and `"cl_dga"` (`line 172`, which also reads `sources.metadata_field_catalog`).

## Settled decisions and requirements

### 1. Pin fixed producer `RivRetrieve` revisions for the 5 holdout providers and remove the test carve-out

- Determine each of the 5 providers' actual **producer `RivRetrieve` commit SHA** for its currently retained `native.parquet` from `verification-evidence` collection provenance, lineage, or intake history (do not guess or reuse an arbitrary archive commit).
- **`au_bom` and `fi_syke`:**
  - In `verification-evidence`, add `"native_revision": "<40-hex-producer-sha>"` to `maintenance/catalogue/au_bom/official/catalogue.json` and `maintenance/catalogue/fi_syke/official/catalogue.json` (and update any archive declaration test that asserts exact top-level keys if needed).
  - In `src/rivretrieve/_internal/providers/au_bom/generate_catalogue.py` and `src/rivretrieve/_internal/providers/fi_syke/generate_catalogue.py`, read `selection["native_revision"]`, explicitly validate that it is a 40-character lowercase hex `GitRevision` (`^[0-9a-f]{40}$`)—raising `FatalContractError` if absent or malformed rather than letting invalid strings fall through to `pydantic.ValidationError`—and pass it to `NativeTableIdentity(..., revision=native_revision, ...)` instead of `native_member.archive_revision`.
- **`de_pegelonline`, `nl_rws`, and `lv_lvgmc`:**
  - Define a fixed `NATIVE_TABLE_REVISION` constant (40-hex producer `RivRetrieve` commit SHA) in Python for each provider and pass it to `NativeTableIdentity(..., revision=NATIVE_TABLE_REVISION, ...)` instead of `native_member.archive_revision`.
  - Keep `CATALOGUE_BUILD_DECLARATIONS` consistent if a new symbol or module reference is involved.
- **Republish the 5 packaged catalogues (`au_bom`, `fi_syke`, `de_pegelonline`, `nl_rws`, `lv_lvgmc`):**
  - Run the private `verification-evidence` coordinator (`verify.py`) against reviewed revisions of both repositories per `docs/maintenance/evidence.md`, inspect the generated outputs, and stage the updated packaged catalogue artifacts for those 5 providers so committed `catalogue/provenance.json` pins the fixed producer revision.
- **Delete the test carve-out:**
  - Remove lines 2413–2423 of `tests/test_catalogue_origin_certification.py` so `assert rebuilt_claims == committed_claims` is enforced strictly across all 43 built-in providers without normalizing `native_table.revision`.

### 2. Scoped cross-platform float tolerance for `pyproj`-computed coordinates only

- **Never relax non-`pyproj` data:** Keep `check_exact=True` for all non-`pyproj` providers, all non-coordinate columns of `stations.parquet` (`provider_id`, `station_id`, `crs`, etc.), and all other Parquet tables (`products.parquet`, `station_products.parquet`, `physical_facts.parquet`, `source_series.parquet`, `series_claims.parquet`, `station_metadata.parquet`).
- **Never alter production coordinate precision:** Do not round `PyprojCrsConversion` or `_ertm_to_etrs89` outputs, and do not rebuild catalogues for providers outside the 5 `native_revision` holdouts.
- **Test-side (`tests/_catalogue.py` and `tests/test_catalogue_origin_certification.py`):**
  - Support comparing specified float columns with a tight absolute tolerance (`abs_tol=1e-12`, ~0.1 μm on Earth — ~100× above 1–2 ULP `pyproj` rounding while still catching any datum/CRS/projection bug) while enforcing exact schema, column order, row order, dtypes, null/NaN positions, and bit-for-bit equality on every other column.
  - Apply this tolerance in `test_native_composition_root_rebuilds_committed_artifacts_without_network` **only** to `stations.parquet`'s `("latitude", "longitude")` columns and **only** for providers whose `build_catalogue()` runs `pyproj` (`de_rlp`, `dk_vanda`, `ee_est`, `es_aca`, `es_cedex`, `il_iwa`, `it_sir`, `si_arso`—matching the `PyprojCrsConversion` / `SirMixedCoordinateConversion` origin declarations).
- **Generator-side (`fi_syke`):**
  - Replace bare `.equals()` in `fi_syke/generate_catalogue.py:433` with a parity check that requires exact schema, column order, row order, dtypes, null/NaN positions, and exact values on all non-projected columns, while allowing `abs_tol=1e-12` strictly on `latitude_etrs89` and `longitude_etrs89`.
  - After that parity check succeeds, return `retained_native` from `fi_syke.read_catalogue_sources()` (matching `it_bolzano`, `de_pegelonline`, `lv_lvgmc`, `ar_ina`, `be_wal`, and `si_arso`) and update its docstring (`line 378`) to reflect the `pyproj` coordinate tolerance. Returning `retained_native` keeps `fi_syke`'s `stations.parquet` aligned with the SHA-256-attested retained `native.parquet` and bit-for-bit deterministic across platforms (`check_exact=True`).
  - Leave `it_bolzano` exact (`check_exact=True` on `stations.parquet` and exact `.equals()` on its 8-decimal-rounded `native.parquet`, where `abs_tol=1e-12` is a no-op).

### 3. Minor test hygiene

- Add `"cl_dga"` and `"dk_vanda"` to the `@pytest.mark.parametrize("provider", ...)` list of `test_selected_source_adapter_passes_explicit_source_selection` in `tests/test_catalogue_origin_certification.py` (supplying `metadata_field_catalog=None` on its test `SimpleNamespace`), so all 26 `selection.json` providers are covered.

## Explicit exclusions and constraints

- **No unrelated catalogue rebuilds:** Only republish the 5 holdout catalogues (`au_bom`, `fi_syke`, `de_pegelonline`, `nl_rws`, `lv_lvgmc`). Do not touch the other 38 packaged catalogues.
- **No new `selection.json` files for `de_pegelonline`, `nl_rws`, or `lv_lvgmc`:** Follow their existing Python attested-constant pattern (`NATIVE_TABLE_REVISION`) rather than inventing new archive declaration formats.
- **Evidence and privacy boundaries:** Follow `docs/maintenance/evidence.md` for every `verification-evidence` change and `verify.py` invocation. Keep controlled source material, private bodies, credentials, and restricted receipts out of public repositories, logs, tests, and PR descriptions.
- **No weakening of digest or origin checks:** `croissant.json` on-disk digest verification (`verify_croissant_distribution_digests`), `native_table.sha256` / `byte_size` checks, and `enforce_catalogue_origins` remain unchanged.

## Externally observable evidence of success

1. **Source-independent checks pass** (`uv run --frozen pytest --logic-only`, `uv run --frozen ruff check`, `uv run --frozen ruff format --check`, `uv run --frozen ty check src`), including unit tests proving:
   - The approximate-float-column frame comparison helper accepts `<= 1e-12°` differences on designated `pyproj` coordinate columns while failing on differences `> 1e-12°`, null vs. finite mismatches, NaN vs. finite mismatches, schema/dtype/order mismatches, and any difference (even 1 ULP) on non-designated columns or non-`pyproj` providers.
   - `fi_syke` native-table reconstruction parity accepts `<= 1e-12°` drift on `latitude_etrs89`/`longitude_etrs89`, returns `retained_native`, and still raises `FatalContractError` on drift beyond tolerance, null mismatches, or any non-coordinate column change.
   - `au_bom` and `fi_syke` read `selection["native_revision"]`, reject missing/invalid `native_revision` with `FatalContractError`, and produce identical `NativeTableIdentity.revision` regardless of `input_receipt`'s `archive_revision`.
   - `de_pegelonline`, `nl_rws`, and `lv_lvgmc` emit their fixed `NATIVE_TABLE_REVISION` regardless of `input_receipt`'s `archive_revision`.
   - `test_selected_source_adapter_passes_explicit_source_selection` includes all 26 `selection.json` providers (including `cl_dga` and `dk_vanda`) and passes.
2. **All-provider controlled verification passes:** Running the private `verification-evidence` `verify.py` coordinator (`--catalogue-inputs`) against `tests/test_catalogue_origin_certification.py` at the newly merged `verification-evidence` commit `A1` passes for **all 43 built-in providers** with no provider exclusions and with the `rebuilt_native["revision"]` carve-out removed—verifying the 5 republished catalogues against `A1` and all 38 untouched catalogues against an archive commit strictly newer than their committed `build_inputs` (complemented by the unit tests in criterion 1 proving the 5 holdout generators ignore `input_receipt`'s `archive_revision`).
3. **Codebase audit confirms zero remaining `native_member.archive_revision` writes to `NativeTableIdentity`** across `src/rivretrieve/_internal/providers/`.

## Material risks and coordination notes

- **Cross-repo sequencing (`verification-evidence` → `RivRetrieve`):** Because `au_bom` and `fi_syke`'s updated generators require `"native_revision"` in `maintenance/catalogue/<provider>/official/catalogue.json`, merge (or review and pin) the `verification-evidence` declaration PR adding `"native_revision"` to those two files first, then run `verify.py` against that reviewed archive SHA to republish the 5 catalogues and verify the full `tests/test_catalogue_origin_certification.py` run before merging the `RivRetrieve` PR.
- **Verifying the 5 producer commit SHAs:** `inventory/collections.json` in `verification-evidence` does not include a top-level `producer_commit` field on collection entries. Recover each exact producer `RivRetrieve` SHA from the corresponding archive intake commit, collection manifest/lineage file, or `RivRetrieve` git history that produced the exact `native.parquet` SHA-256; if any of the 5 retained `native.parquet` files lacks an unambiguous recorded producer SHA in the archive, inspect the exact git history and verify the SHA matches the code that reproduces the retained `native.parquet` bytes/rows.
- **Concurrent work in flight:** Issues `#1483`, `#1411`, and `#1610` are actively running around this time (`#1610` touches `es_aca`'s catalogue). Rebase/align against latest `main` before final `verify.py` certification so all 43 providers (including any updated `es_aca` catalogue) pass cleanly together.

## Open to implementation

- Exact factoring and module placement of the approximate-float-column Polars frame comparison helper (e.g., a shared helper under `src/rivretrieve/_internal/catalogues/` reused by `fi_syke` and `tests/_catalogue.py`, or separate lightweight helpers).
- Exact mechanism in `tests/test_catalogue_origin_certification.py` for identifying `pyproj`-coordinate providers (e.g., deriving them automatically from `DECLARATIONS` via `PyprojCrsConversion` / `SirMixedCoordinateConversion`, so future `PyprojCrsConversion` ports automatically enroll).
- Exact placement of `NATIVE_TABLE_REVISION` (`origins.py` vs. `generate_catalogue.py`) for `de_pegelonline`, `nl_rws`, and `lv_lvgmc`, consistent with existing provider conventions and `CATALOGUE_BUILD_DECLARATIONS`.
