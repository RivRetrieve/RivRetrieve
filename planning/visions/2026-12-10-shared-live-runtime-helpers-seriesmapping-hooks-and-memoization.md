# Shared live-runtime helpers, SeriesMapping hooks, and memoization

Extract high-leverage shared live-runtime helpers, fix the copy-pasted `_fact_signature` contract bug across 8 providers, memoize `SeriesMapping` and static `series.py` construction on live hot paths, and add minimal opt-in hooks to `SeriesMapping` / `parse_mapped_*` so existing mapped callers drop post-hoc patching—without turning `provider_series.py` into a heavy framework.

This work is part of [Program #1239](https://github.com/RivRetrieve/RivRetrieve/issues/1239), grounded in [discussion #1247](https://github.com/RivRetrieve/RivRetrieve/issues/1247) and the audit in [#1214](https://github.com/RivRetrieve/RivRetrieve/issues/1214) (re-verified on `main` at `9ec0c7aa`, after blockers [#1240](https://github.com/RivRetrieve/RivRetrieve/issues/1240) and [#1245](https://github.com/RivRetrieve/RivRetrieve/issues/1245) landed). Implementing the changes below completes #1247; publishing this vision alone leaves #1247 open.

## Settled decisions and required changes

### 1. Centralize a bug-free `reuse_known_series` helper (P2-4)

- **Repository fact:** 8 providers copy-paste near-identical `reused_series` / `_reused_series` / `_reuse_series` + `_fact_signature` helpers:
  - `src/rivretrieve/_internal/providers/ar_ina/parse.py:50-80`
  - `src/rivretrieve/_internal/providers/at_ehyd/parse.py:1388-1416` (`_reused_series`)
  - `src/rivretrieve/_internal/providers/be_wal/series.py:253-283`
  - `src/rivretrieve/_internal/providers/co_ideam/parse.py:456-484` (`_reused_series`)
  - `src/rivretrieve/_internal/providers/ee_est/series.py:383-412`
  - `src/rivretrieve/_internal/providers/ie_opw/series.py:376-405`
  - `src/rivretrieve/_internal/providers/it_arpae/parse.py:68-98` (`_reuse_series`)
  - `src/rivretrieve/_internal/providers/si_arso/parse.py:64-94`
- **Defects in the copies:**
  1. All 8 omit `EvidenceFact.state` and `source_unit_definition` from `_fact_signature`.
  2. 6/8 drop `candidate.variant` (keeping `definition.variant`), whereas `be_wal` and `it_arpae` unconditionally overwrite `definition.variant` with `candidate.variant`.
  3. All 8 unconditionally overwrite `definition.identity` with `candidate.identity`, ignoring `_IDENTITY_ORIGIN_RANK` (`mapping < catalogue < response`, enforced in `src/rivretrieve/_internal/driver.py:542-570` and `src/rivretrieve/_internal/store/accumulation.py:101-131`).
- **Decision:** Add a single canonical `reuse_known_series` helper in `src/rivretrieve/_internal/source_series.py` that:
  - matches physical-fact segments using the full semantic signature including every `EvidenceFact`'s `(value, state)` and `source_unit_definition`;
  - respects `_IDENTITY_ORIGIN_RANK` (`mapping < catalogue < response`) so a lower-ranked `known_series` identity does not downgrade a higher-ranked `"response"` identity;
  - selects `variant` consistently from the higher-ranked origin series (falling back to the other series's non-`None` `variant` rather than dropping it).
- **Migration:** Replace all 8 provider-local copies and their call sites (including re-exports such as `ee_est/fetch.py` where applicable) with `reuse_known_series`, and add unit tests covering each of the three fixed bugs.

### 2. Add shared `ObservationAnnotationTable` construction helpers (P2-3)

- **Repository fact:** 18/29 providers manually assemble the 7 `OBSERVATION_STRUCTURAL_SCHEMA` columns (`series_id`, `facts_id`, `station_id`, `product_id`, `time`, `time_zone`, `measured`) before calling `ObservationAnnotationTable.from_rows(...)` (`src/rivretrieve/_internal/source_annotations.py:328`):
  - 15/18 emit 1:1 measured rows (`measured=True`, `measurement_indices=range(n)`): `be_wal`, `br_ana`, `ca_eccc`, `ch_foen`, `co_ideam`, `de_pegelonline`, `dk_vanda`, `ee_est`, `fi_syke`, `fr_hubeau`, `fr_hydroportail`, `nl_rws`, `no_nve`, `uk_nrfa`, `usgs_nwis`.
  - 1/18 (`au_bom`) emits sparse measured rows.
  - 2/18 (`bg_nimh`, `ie_opw`) emit mixed measured/unmeasured slots; `ie_opw/parse.py` has two sites (`L636` daily and `L835-855` interval), the latter converting a Polars `Series` of `measurement_indices` via `.to_list()` because `from_rows(...)` accepts `Sequence[int | None]` only.
- **Decision:**
  - Add `ObservationAnnotationTable.from_measured_rows(...)` in `src/rivretrieve/_internal/source_annotations.py` to build validated observation annotation tables from measured rows and provider annotation columns without repeating `OBSERVATION_STRUCTURAL_SCHEMA` boilerplate.
  - Support a Polars `Series` for `measurement_indices` in `from_rows(...)` (or add a sibling mixed measured/unmeasured helper) so `ie_opw` eliminates its `.to_list()` round-trip while preserving unmeasured-slot semantics in `ie_opw` and `bg_nimh`.
- **Migration:** Migrate the 18 providers onto the shared helper(s) while preserving exact schemas, dtypes, ordering, sparse rows (`au_bom`), and unmeasured slots (`bg_nimh`, `ie_opw`).

### 3. Memoize `SeriesMapping` and static `series.py` construction (P4-2)

- **Repository fact:**
  - `SeriesMapping.physical_facts()` (`src/rivretrieve/_internal/provider_series.py:66-108`) and `SeriesMapping.identity()` (`L120-127`) are unmemoized; every call reconstructs 10 `EvidenceFact` models, 1 `PhysicalFacts` model, serializes JSON, hashes `stable_id`, and copies the model (benchmarked 17×–290× faster when cached in #1214). `SeriesMapping` is `@dataclass(frozen=True)` and holds `source_unit_definition: SourceUnitCodeDefinition | None` (a frozen Pydantic model), so caching must respect immutability and hashability. Note also that `dk_vanda`, `pe_senamhi`, and `fr_hydroportail` construct fresh `SeriesMapping` instances per call, so per-instance caching alone will miss on those paths unless caching is value-keyed or those factories are also memoized.
  - 12 live providers construct `PhysicalFacts` / `SourceSeries` in custom `series.py` (or `official_series.py`) modules without memoization: `ar_ina`, `at_ehyd`, `au_bom`, `bg_nimh`, `br_ana`, `ch_foen`, `co_ideam`, `de_pegelonline`, `it_arpae`, `nl_rws`, `no_nve`, and `si_arso` (plus `dk_vanda/series.py`'s `stage_facts`, `stage_identity`, and `series_mappings`).
  - `src/rivretrieve/_internal/providers/nl_rws/parse.py:162, 238` calls `resolve_response_series(...)` twice per `WaarnemingenLijst` entry (once as a probe for `probe.series_id`, then again to build the final series).
- **Decision:**
  - Memoize `SeriesMapping.physical_facts()` and `SeriesMapping.identity()` in `src/rivretrieve/_internal/provider_series.py` (automatically speeding up all `SeriesMapping`-backed live providers and offline catalogue loops).
  - Memoize static `PhysicalFacts` / `SourceSeries` construction in the unmemoized custom `series.py` modules (and `dk_vanda/series.py:stage_facts`) where inputs are bounded/static, without retaining mutable cross-request state.
  - Remove the redundant `resolve_response_series` probe call in `nl_rws/parse.py` so each `WaarnemingenLijst` entry resolves its series once.

### 4. Keep `SeriesMapping` / `parse_mapped_*` lean with minimal opt-in hooks (P2-2)

- **Repository fact:** Auditing all 9 providers cited in #1247 showed:
  - 3 providers already call `parse_mapped_*` and only use closure side-channels or post-hoc `replace()` / `model_copy()` for annotations or `variant`: `fr_hubeau`, `fr_hydroportail`, and `dk_vanda` (`temperature`). Additionally, `ba_fhmzbih/parse.py:221-228` calls `parse_mapped_series` and patches `coverage="observations"` post-hoc.
  - Only 2 non-mapped providers (`fi_syke`, `ee_est`) would cleanly migrate even if all 4 hooks from #1214 were added.
  - The other 4 providers plus `dk_vanda` (`stage`) do not fit `parse_mapped_*` cleanly: `dk_vanda` (`stage`, 1:2 variant series per payload), `be_wal` (lookup endpoint + response-derived `ts_id` known only after decoding body), `ie_opw` (split pre/post `UNRESOLVED` outcomes, `covered_window` inventory bounds, unmeasured slots, two formats), `bg_nimh` (unmeasured slots, series annotations on `EMPTY`, custom `EMPTY` reasons, non-standard `series_id` hash), and `uk_nrfa` (separate `/station-info` payload + 3 series annotation tables).
- **Decision:** Keep `SeriesMapping` and `parse_mapped_series` / `parse_mapped_group` focused on simple static-mapping providers rather than expanding them into a high-parameter framework for two additional adopters. Add only the minimal opt-in hooks that eliminate post-hoc patching on **existing** mapped callers:
  1. An observation-annotation return channel on `parse_mapped_series` / `parse_mapped_group` (removing closure mutation and post-hoc `replace(parsed, annotations=...)` in `fr_hubeau`, `fr_hydroportail`, and `dk_vanda` `temperature`).
  2. Optional `variant` on `SeriesMapping` (removing post-hoc `model_copy(update={"variant": ...})` in `fr_hydroportail`).
  3. Optional `coverage` (supporting `"observations"` cleanly on `RetrievalOutcome`) so `ba_fhmzbih` drops its post-hoc `outcomes` patching.
- **Explicit boundary:** Do **not** migrate `fi_syke`, `ee_est`, `be_wal`, `ie_opw`, `bg_nimh`, `uk_nrfa`, `dk_vanda` (`stage`), or the 12 dynamic 1:N live parsers onto `parse_mapped_*`. They remain explicit parsers using the standalone composable helpers from Sections 1–3.

## Scope boundaries and exclusions

- **In scope:** The shared helpers in `source_series.py`, `source_annotations.py`, and `provider_series.py`; provider migrations for Sections 1–4; memoization of `SeriesMapping` and static `series.py` constructors; removing the double `resolve_response_series` call in `nl_rws/parse.py`; and targeted unit/contract tests for all new helpers, bug fixes, and memoization behavior.
- **Out of scope:** Migrating `fi_syke`, `ee_est`, `be_wal`, `ie_opw`, `bg_nimh`, `uk_nrfa`, `dk_vanda` (`stage`), or the 12 dynamic 1:N providers onto `parse_mapped_*`; `BulkStore` consolidation ([#1246](https://github.com/RivRetrieve/RivRetrieve/issues/1246)); offline catalogue tooling ([#1241](https://github.com/RivRetrieve/RivRetrieve/issues/1241), [#1242](https://github.com/RivRetrieve/RivRetrieve/issues/1242)); columnar parsing hot-path refactors ([#1248](https://github.com/RivRetrieve/RivRetrieve/issues/1248)); broad maintainer doc refreshes ([#1249](https://github.com/RivRetrieve/RivRetrieve/issues/1249)); and [#1236](https://github.com/RivRetrieve/RivRetrieve/issues/1236).

## Externally observable evidence of success

- Zero provider-local `_fact_signature` / `reused_series` / `_reuse_series` copies remain across the 8 providers; all 8 use `reuse_known_series` from `source_series.py`, with tests proving:
  - differing `EvidenceFact.state` or `source_unit_definition` prevents false fact reuse;
  - `variant` is preserved consistently;
  - lower-ranked `known_series` identities (`mapping` / `catalogue`) do not downgrade higher-ranked (`response`) identities.
- All 18 annotation-producing providers use the shared `ObservationAnnotationTable` helper(s), and `ie_opw/parse.py` no longer performs a `.to_list()` round-trip for `measurement_indices`.
- `SeriesMapping.physical_facts()` and `SeriesMapping.identity()` return cached immutable objects across repeated calls without breaking hashability or equality; static `series.py` constructors across the listed unmemoized live providers are memoized; `nl_rws/parse.py` resolves each series once per entry.
- `fr_hubeau`, `fr_hydroportail`, `dk_vanda` (`temperature`), and `ba_fhmzbih` use the new opt-in `SeriesMapping` / `parse_mapped_*` hooks with no closure side-channels or post-hoc `replace()` / `model_copy()` patches on `ParsedSeries` / `SourceSeries` / `RetrievalOutcome`.
- `uv run ruff check`, `uv run ruff format --check`, `uv run ty check src`, and `uv run pytest --logic-only` all pass cleanly.

## Open to implementation

- Exact return type / wrapper shape for the `parse_mapped_series` / `parse_mapped_group` observation-annotation channel.
- Exact caching mechanism for `SeriesMapping` (for example, value-keyed `@lru_cache` on hashable fields or memoized factory helpers alongside internal caching) and bounded `@lru_cache` / `@cache` placement in provider `series.py` modules.
- Whether small local helpers for `SeriesAnnotationTable` construction or `ie_opw` / `si_arso` `parse_group` reassembly pay for themselves cleanly without over-abstracting.
