# Deduplicate and Bound `mlcroissant` Table Scans Across Repo and Wheel Tests

- **Associated discussion issue:** [RivRetrieve/RivRetrieve#1279](https://github.com/RivRetrieve/RivRetrieve/issues/1279) (follow-up split out from [#675](https://github.com/RivRetrieve/RivRetrieve/issues/675)).
- **Completion relationship:** Implementing this vision completes [#1279](https://github.com/RivRetrieve/RivRetrieve/issues/1279).

## Outcome

Eliminate redundant full-table `mlcroissant` row-by-row Python scans over large provenance catalogues across both the repository descriptor test (`tests/test_catalogue_descriptor.py`) and the installed-wheel closure-oracle test (`tests/test_packaging_carries_catalogues.py`), breaking the single-test Amdahl floor under parallel `pytest-xdist` execution while keeping direct installed-wheel `mlcroissant` extraction checks, full schema/value coverage, and every existing wheel/closure guarantee intact.

## Why It Matters (Observed Repository Facts)

- Third-party `mlcroissant` (`mlcroissant._src.operation_graph.operations.field.ReadFields.call`) reads a Parquet table into pandas in tens of milliseconds, then yields records in 100-row chunks via a pure-Python `df[i : i + 100].apply(_get_result, axis=1)` loop. Because `ReadFields.call` is a forward generator starting at row 0, reaching later rows always pays the full linear scan cost.
- When `test_reference_loader_extracts_all_five_evidence_relations` (`tests/test_catalogue_descriptor.py:588`) and `_CLOSURE_ORACLES` (`tests/test_packaging_carries_catalogues.py:170`) were introduced in commit `b306a4dd` (2026-09-14), `br_ana` contained only **42 evidence rows** total (`facts: 32, acquisitions: 1, bindings: 2, binding_facts: 7, external_inputs: 0`). After adopted telemetry was added, `br_ana` grew **17,844×** to **749,432 rows** (`facts: 107,583, acquisitions: 56, bindings: 107,554, binding_facts: 107,577, external_inputs: 426,662`).
- Current evidence row counts and measured single-process durations (macOS Apple Silicon, Python 3.13.14; proportionally ~5–6× slower on the Linux Xeon benchmarked in #675):

| Provider | Total evidence rows | `parse_catalogue_evidence` (Polars) | `mlcroissant` full scan | Repo test (`test_catalogue_descriptor.py`) | Wheel test (`test_wheel_evidence_closure_oracle`) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `br_ana` | 749,432 | 0.40 s | 12.51 s | 12.68 s | 14.35 s |
| `fr_hubeau` | 218,485 | 0.38 s | 5.12 s | 5.02 s | 6.33 s |
| `fr_hydroportail` | 74,158 | 0.06 s | 1.48 s | *(not parametrized)* | 2.30 s |
| `th_thaiwater` | 13,283 | 0.03 s | 0.30 s | 0.37 s | 1.40 s |
| `ba_fhmzbih` | 1,895 | 0.01 s | 0.06 s | 0.13 s | 0.94 s |
| `pl_imgw` | 158 | 0.002 s | 0.02 s | 0.09 s | 0.83 s |

- Under `pytest -n auto --dist worksteal`, deduplicating only the wheel test would leave the `br_ana` repo test (`12.68 s` locally; `~63 s` on Xeon) as an almost unchanged single-test Amdahl floor. Bounding large-catalogue `mlcroissant` scans in both tests drops the `br_ana` floor to `~2.1 s` locally (wheel) and `~0.3 s` (repo) and prevents future large national catalogues from reintroducing single-core bottlenecks.
- All 29 built-in providers share one fixed physical schema (`EVIDENCE_SCHEMAS` in `src/rivretrieve/_internal/catalogues/evidence.py`) and one pure Croissant RecordSet generator (`_evidence_record_sets()` in `src/rivretrieve/_internal/catalogues/descriptor.py:45-86`) with no provider-specific schema logic.
- Exact byte-for-byte identity between every committed runtime catalogue file (`*/catalogue/*` excluding `native.parquet`) and both the built `wheel` and `sdist` is already enforced by `tests/test_packaging_excludes_catalogue_build_inputs.py::test_distribution_keeps_only_runtime_catalogues` (`L65-88`). Offline `mlc.Dataset(...)` validation and distribution SHA-256 verification across all 29 providers are already enforced by `tests/test_catalogue_descriptor.py::test_every_committed_descriptor_passes_reference_validator_without_network` (`L132-166`).

## Settled Decisions & Requirements

### 1. Full 5-Relation `mlcroissant` Extraction on Representative Small Catalogues
Keep full row-by-row `mlcroissant` extraction and Polars frame-equality comparison across all 5 `provenance_*` relations in **both** `tests/test_catalogue_descriptor.py` and `tests/test_packaging_carries_catalogues.py` for:
- `ba_fhmzbih` (1,895 rows, ~0.06 s): has zero all-null columns across all 5 evidence tables and exercises nulls, empty and non-empty `List(String)` values, availability locators, and material identities.
- `pl_imgw` (158 rows, ~0.02 s): additionally exercises all-null locator columns (`facts.{carrier, station_id, product_id, locator_role}`).

### 2. Bounded `mlcroissant` Extraction on Large Catalogues (Repo & Installed Wheel)
For large catalogues (`br_ana`, `fr_hubeau`, `fr_hydroportail`) in **both** `tests/test_catalogue_descriptor.py` and `tests/test_packaging_carries_catalogues.py`:
- Instantiate `mlc.Dataset(...)` offline with network sockets denied (proving descriptor loading and relative Parquet path resolution work against both repo paths and installed `site-packages` paths via `importlib.resources.files(...)`).
- Extract a bounded leading slice of rows from each of the 5 `provenance_*` RecordSets via `itertools.islice(dataset.records(prefix), ...)` and assert exact equality (`pl_testing.assert_frame_equal`) against the corresponding leading slice of the Parquet table (matching the existing bounded `islice` pattern already used for `stations` and `station_products` in `tests/test_catalogue_descriptor.py:285-303`).
- Include `fr_hydroportail` in the repository evidence-extraction test coverage alongside `br_ana` and `fr_hubeau` (closing the current omission where `fr_hydroportail` was only checked in the wheel test).

### 3. Preserve Every Non-`mlcroissant` Installed-Wheel Guarantee
Inside `tests/test_packaging_carries_catalogues.py::test_wheel_evidence_closure_oracle` (`_PROFILE_VERIFICATION`, `L300-560`), preserve **all** existing checks for all 6 `_CLOSURE_ORACLES` providers (`fr_hubeau`, `fr_hydroportail`, `ba_fhmzbih`, `th_thaiwater`, `pl_imgw`, `br_ana`):
- Isolated `python -I -B` subprocess, `PYTHONPATH` absent, `rivretrieve.__file__` under `sys.prefix`, network sockets disabled, and `importlib.resources.files("rivretrieve._internal.providers")` path resolution.
- `rivretrieve.describe(provider)`, `EvidenceHeader` validation, SHA-256 and `contentSize` checks for `provenance.json` and all 5 evidence Parquets, and full Polars `parse_catalogue_evidence(header, bodies)` validation over every row.
- `rdflib` JSON-LD `CR.key` / non-`SC.key` checks and descriptor metadata checks (`record["key"]`, field order, `references`, `isArray` / `arrayShape`).
- Keep `L477` (`expected.schema == schema`) on the full Polars `expected` frame (`pl.read_parquet(...)` at `L476`) and keep `L478` (`plt.assert_frame_equal(actual, ...)`) comparing `mlcroissant`-extracted `actual` against `expected` (for full-scan providers) or `expected.head(limit)` (for bounded providers).
- Compute the full-table relational integrity checks currently tied to `actual`/`extracted` (`L479-480`, `L489-503`, and `L544-546` — key uniqueness, header `row_count`, foreign-key closure, ordinal bounds, acquisition source ownership, `recording_ids` subset, and `fr_hydroportail`'s `public_station_search` URL check) directly from the full Polars `expected` frames already read at `L476` so full-table relational integrity stays verified independently of `parse_catalogue_evidence` and without waiting on `mlcroissant`'s Python row loop.
- All pinned historical closure oracles (`resolve_evidence`, `historical_closure_evidence`, `historical_recording_locations`), `pl_imgw` RDF ancestry, `verified_catalogue_terms`, `descriptor_terms`, `fr_hydroportail` source checks, and `br_ana` adopted-product checks.

### 4. Recalibrate `pytest-xdist` Scheduling Weights
Update `_XDIST_HEAVY_NODE_COSTS` in `tests/_distribution.py:23-82` so static relative weights match post-change runtimes rather than reserving top worker slots for fast tests: remove or update the sub-second repo test entries (`L24`, `L30`) and recalibrate any `test_wheel_evidence_closure_oracle[...]` entries (`L25`, `L29`, `L63-64`, `L67-68`, noting that `direct_distribution` tests already receive fallback weight `35` at `tests/_distribution.py:149-155`).

## Scope Exclusions & Constraints

- **Test-suite change only:** Do not change production library code under `src/`, public APIs, or committed packaged catalogue artifacts.
- **No weakening of offline or isolation guarantees:** Keep network denial, isolated wheel subprocesses, and byte-identity checks unchanged.
- **No parallel validators:** Follow `docs/maintenance/testing.md`—share small extraction/decoding helpers only where they remove repetition without duplicating library validation logic. (Note: `_PROFILE_VERIFICATION` runs in an isolated `python -I -B` subprocess where `tests/` is not importable, so any shared helper used inside it must be injected via `inspect.getsource(...)`, matching `tests/test_packaging_carries_catalogues.py:591-592`.)

## Accepted Coverage Trade-Off & Risk

- Because all 29 providers share `EVIDENCE_SCHEMAS` and `_evidence_record_sets()`, and Polars `parse_catalogue_evidence` still validates every row of every table, the only defect bounded extraction could miss relative to a full 749k-row `mlcroissant` scan is a row-value-specific casting quirk inside third-party `mlcroissant._src.operation_graph.operations.field._cast_value` occurring only after the sampled leading prefix in a large table whose full bytes already passed Polars validation (for example, `br_ana` has one null `external_inputs.source_ordinal` at row index 426,546, while nullable `UInt32` is still exercised in full by `ba_fhmzbih`'s `bindings` table). This trade-off is explicitly accepted.
- Do not silently skip checking empty relations: if any relation in a bounded provider is empty (0 rows), the bounded slice assertion must still compare against the empty Polars table cleanly without failing on `next(...)` or empty DataFrame schema inference.

## Evidence of Success

- Affected tests pass with zero skips or weakened non-`mlcroissant` assertions:
  - `uv run --frozen pytest --logic-only tests/test_catalogue_descriptor.py tests/test_packaging_carries_catalogues.py tests/test_packaging_excludes_catalogue_build_inputs.py`
  - Full source-independent suite: `uv run --frozen pytest --logic-only -n auto --dist worksteal`
  - Static checks: `uv run --frozen ruff check`, `uv run --frozen ruff format --check`, `uv run --frozen ty check src`.
- Direct before-versus-after timing measurements (same selected tests, Python version, and isolation conditions per `docs/maintenance/testing.md`) confirm:
  - Full 5-relation `mlcroissant` extraction runs on `ba_fhmzbih` and `pl_imgw` in both repo and installed-wheel tests.
  - Bounded `mlcroissant` extraction runs on `br_ana`, `fr_hubeau`, and `fr_hydroportail` in both repo and installed-wheel tests, eliminating the multi-second full-table scans on large catalogues.
  - `test_wheel_evidence_closure_oracle[br_ana]` drops from the top single-test bottleneck to ~1–3 s locally, and the corresponding `br_ana` repo descriptor extraction test drops to `< 1 s` locally (with proportional reductions on CI/Xeon).

## Open to Implementation

- Exact leading slice size for bounded large-catalogue extraction (e.g., 1–5 rows per relation) and whether `th_thaiwater` (13,283 rows, ~0.30 s) remains in the full-scan set or moves to the bounded set.
- Exact test function naming, parametrization layout, and helper structure in `tests/test_catalogue_descriptor.py` and `tests/test_packaging_carries_catalogues.py`.
- Exact recalibrated numeric weights in `tests/_distribution.py::_XDIST_HEAVY_NODE_COSTS` based on post-change timing measurements.
