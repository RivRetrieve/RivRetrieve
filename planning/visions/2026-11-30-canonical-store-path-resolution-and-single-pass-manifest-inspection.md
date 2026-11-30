# Canonical store path resolution and single-pass manifest inspection

## Outcome and motivation

Reading a local compiled bulk store (`ca_eccc`, `cl_dga`, `pl_imgw`) through a default cache directory that traverses a symlink (for example `/home/user -> /mnt/homes/user`) currently runs `integrity.inspect_integrity` twice on every `rr.fetch` and `rr.fetch_by_provider`, roughly doubling fetch time without changing results. This defect is tracked in [RivRetrieve#1151](https://github.com/RivRetrieve/RivRetrieve/issues/1151).

Investigation showed two layered causes behind the ~10 s symlinked fetch latency reported on `ca_eccc`:

1. **Path-spelling mismatch across resolution and reader boundaries:** built-in bulk stores register an unresolved default path, `_resolve_store_root` passes registered local paths through unchanged, and `StoreReader` keys `status()` by the canonical path from `inspect_lifecycle` while `query()` and `evidence()` key by the raw caller path. The same mismatch also leaks into sibling cache operations (`clear_cache`, `cache_status`, `recover_cache`).
2. **Redundant manifest work and an O(N^2) validator inside each single inspection:** profiling a synthetic `ca_eccc`-scale compiled store (15,000 `SourceSeries`, 240 partitions, 34.8 MB `manifest.json`) measured 6.72 s for one `inspect_integrity` call. Roughly 99% of that time comes from reading `manifest.json` four times, parsing it three times with an allocating path-tracking pass, running `_metadata` Pydantic validation four times (six times on accumulated stores), executing an O(N^2) tuple-membership scan inside `InventorySnapshot.check`, and recompiling the JSON schema validator on every call. Hashing `manifest.json` and inspecting the directory inventory together take ~44 ms.

This vision defines two sequential, backend-only deliverables:

- **PR 1 (completes [RivRetrieve#1151](https://github.com/RivRetrieve/RivRetrieve/issues/1151)):** Canonicalise local store paths consistently at registration, composition (`_resolve_store_root`), and inside `StoreReader`, eliminating duplicate inspections and aligning sibling cache operations while preserving all symlink safety invariants.
- **PR 2 (follow-up performance change, related to [RivRetrieve#1151](https://github.com/RivRetrieve/RivRetrieve/issues/1151)):** Eliminate redundant work and the O(N^2) check inside single-pass store inspection (Tier 1) without changing on-disk store formats, adding cross-request caches, or weakening any verification check.

On-disk manifest format redesign (format v13) is explicitly deferred to a dedicated future effort tracked in [RivRetrieve#1159](https://github.com/RivRetrieve/RivRetrieve/issues/1159). This vision does not deliver #1159.

## Scope and explicit exclusions

**In scope:** Shared backend store, discovery, registration, registry, and domain-model modules only (`src/rivretrieve/_internal/discovery.py`, `src/rivretrieve/_internal/providers/registration.py`, `src/rivretrieve/_internal/registry.py`, `src/rivretrieve/_internal/bulk.py`, `src/rivretrieve/_internal/store/reader.py`, `src/rivretrieve/_internal/store/integrity.py`, `src/rivretrieve/_internal/store/validation.py`, `src/rivretrieve/_internal/store/remote.py`, `src/rivretrieve/_internal/source_series.py`) and their tests.

**Explicit exclusions:**
- **No provider ports or provider-module refactors:** Do not modify individual provider packages under `src/rivretrieve/_internal/providers/<provider_id>/`.
- **No process-global cross-request manifest cache (Tier 2):** Keep the per-request `StoreReader` lifecycle unchanged; do not retain parsed manifests in process-global memory across separate `rr.fetch` calls.
- **No on-disk format changes (Tier 3):** Keep compiled store format revision 12, accumulated store format revision 11, and `integrity.json` byte-compatible so existing local caches work with no re-download or cache rebuild.

## Deliverable 1: Canonical store path resolution (PR 1)

### Observed repository facts

- `src/rivretrieve/_internal/providers/registration.py` (`register_lazy_manifest` and `register_manifest`) registers built-in bulk stores using `Path(user_cache_dir("rivretrieve")) / item.provider_id / "store"` without resolving `cache_root` or the default cache directory. Live providers register `observation_store=None`.
- `src/rivretrieve/_internal/discovery.py` (`_resolve_store_root`) resolves `RIVRETRIEVE_CACHE_DIR` and the live-provider fallback (`Path(user_cache_dir("rivretrieve")).resolve() / provider_id / "store"`), but returns a local `registered` store path unchanged (`Path(registered)`).
- `src/rivretrieve/_internal/registry.py` (`_ProviderHandle.observations`) can pass `self._store_root` directly to `_drive_store` when `store is None`, bypassing `_resolve_store_root`.
- `src/rivretrieve/_internal/store/reader.py` (`StoreReader`):
  - `status()` calls `inspect_lifecycle(store)` (which canonicalises via `lifecycle._root`: `Path(root).absolute()`, refusing if `root.parent.is_symlink()`, then `root.parent.resolve() / root.name`) and caches preparation under `StoreRoot(state.committed_path)`.
  - `query()` and `evidence()` call `require_readable_store(store)` (which runs `inspect_lifecycle` and discards the returned `LifecycleState`), then call `self._prepare(store, provider_id)` using the raw caller path. `query()` also looks up `self._verified[(query.store, query.provider_id)]` with the raw path.
- `src/rivretrieve/_internal/bulk.py` (`clear_cache`) computes `sizes` using `_pending_download_paths(path.parent)` (unresolved) while `clear_store` returns canonical paths from `lifecycle._root`. Under a symlinked default cache, `sizes.get(item, 0)` drops removed pending-download files (reporting `0` bytes freed for them), and `CacheClearResult.path` disagrees with `removed_paths`. Similarly, `cache_status` (`StoreStatus.store`) and `recover_cache` (`CacheRecoveryResult.path`) report the unresolved path while `committed_path` and `actions` report the resolved path.
- `tests/test_cache_surface.py` (`test_explicit_registered_store_remains_default_without_override`) expects `_resolve_store_root("ca_eccc", registered) == registered` when `registered` has a normal canonical parent under `tmp_path`.

### Required behavior and constraints

1. **Parent-only canonicalisation in `_resolve_store_root`:** For any local `registered` store path (leaving `RemoteStoreRoot` untouched), convert to an absolute path, check `store.parent.is_symlink()` and raise `FatalContractError` if true, then canonicalise parent-only (`store.parent.resolve() / store.name`) so all three local branches of `_resolve_store_root` produce the exact canonical spelling used by `lifecycle._root`.
2. **Resolve cache root at registration:** In `register_lazy_manifest` and `register_manifest`, resolve the explicit `cache_root` or default `Path(user_cache_dir("rivretrieve"))` before appending `item.provider_id / "store"`, keeping `<provider_id>` and `store` unfollowed so symlink checks on those components still operate as designed.
3. **Consistent canonical cache keys in `StoreReader` and `_ProviderHandle`:** Across `status()`, `query()`, and `evidence()`, key `_sealed`, `_witnesses`, and `_verified` by the canonical local store path (parent-only resolution matching `lifecycle._root`, leaving `RemoteStoreRoot` unchanged) so direct or internal callers passing a symlinked-ancestor or relative `StoreRoot` never trigger a cache miss or double inspection. Keep caller-visible return fields (`StoreStatus.store`, `StoreReadResult.store`) consistent with existing direct-reader contracts. Also ensure `_ProviderHandle.observations` (`registry.py`) canonicalises local `store` / `self._store_root` before invoking `_drive_store` so direct custom-registered bulk handles behave consistently with `_resolve_store_root`.
4. **Symlink safety invariant (`src/rivretrieve/_internal/store/lifecycle.py`):**
   - Configured cache ancestors may resolve through symlinks.
   - A symlinked managed provider directory (`<provider_id>`) must continue to be refused before resolution.
   - A symlinked terminal `store` directory must never be followed during resolution, so reads/inspections refuse it and `clear_cache`/`clear_store` unlinks the symlink without touching its target.

### Observable evidence of success (PR 1)

- Regression test reproducing [RivRetrieve#1151](https://github.com/RivRetrieve/RivRetrieve/issues/1151) with a symlinked default cache directory (`user_cache_dir` pointing through a symlink, `RIVRETRIEVE_CACHE_DIR` unset) verifies `integrity.inspect_integrity` is called once per `rr.fetch` (and `rr.fetch_by_provider`) and returns identical data and outcomes.
- Regression test with a symlinked custom registered `observation_store` verifies one `inspect_integrity` call per fetch.
- Direct `StoreReader` regression tests with both a symlinked-ancestor `StoreRoot` and a relative `StoreRoot` verify `status()` followed by `query()` and `evidence()` invokes `inspect_integrity` once and reuses `_verified` partition digests.
- Regression test for `clear_cache`, `cache_status`, and `recover_cache` under a symlinked default cache verifies canonical paths are returned consistently and `clear_cache` accurately includes removed pending-download files in `bytes_freed`.
- Regression tests confirm a symlinked `<provider_id>` directory is still refused and a symlinked terminal `store` entry is still refused on read and unlinked without modifying its target on `clear_cache`.

## Deliverable 2: Single-pass manifest inspection optimization (PR 2)

### Observed bottlenecks (synthetic 15,000-series `ca_eccc`-scale store, 34.8 MB `manifest.json`)

Measured single `inspect_integrity` baseline: **6.72 s**.

1. **Repeated reads, hashing, and JSON parsing (~2.59 s, 39%):** `integrity.py` calls `_read_raw_manifest` at revision check, again inside `_validate_store_contents`, and a third time for `_supporting_outcomes`, plus a fourth disk read in `_digest(manifest.json)`. Each `_read_raw_manifest` call takes ~0.86 s because `object_pairs_hook=_JSONObject` followed by recursive `_materialize_json` allocates a `(*path, key)` tuple for every node in the tree. A direct duplicate-checking hook (`len(dict(pairs)) != len(pairs)`) runs in ~0.33 s.
2. **Repeated `_metadata(raw)` Pydantic validation (~4.10 s, 61%):** Inside `validation.py:_validate_contents`, `_metadata(raw)` runs four times for compiled stores (`_validate_metadata` discards its result; line 951 rebuilds it for `definitions`; `_validate_series_partitions` rebuilds it even when `checked_files` is empty; `_parse_manifest` rebuilds it again) and six times for accumulated stores (`_validate_accumulated`).
3. **Quadratic membership check in `InventorySnapshot.check` (~1.60 s of the 4.10 s above):** `src/rivretrieve/_internal/source_series.py` computes `set(members)` to check uniqueness, discards it, and then evaluates `any(key not in members for key in keys)` against the `tuple` `members` (0.396 s per call on 15,000 members vs 0.0008 s using `member_set`).
4. **Repeated JSON schema loading and meta-schema validation (~0.04 s):** `_validate_manifest_schema` reloads `manifest.schema.json`, parses it, runs `Draft202012Validator.check_schema(schema)`, and instantiates a new validator on every call.
5. **Repeated identical `PhysicalFacts` / `SourceIdentity` structures:** In `ca_eccc`, all 15,000 `SourceSeries` share 2 distinct `PhysicalFacts` dicts and 2 distinct `SourceIdentity` dicts.
6. **Remote store reuse:** `src/rivretrieve/_internal/store/remote.py` also parses `raw_manifest` and then calls `_validate_store_contents`, so sharing single-pass manifest threading improves both local and S3 remote stores as well as `seal_store`.

### Required behavior and constraints

1. **Single read, hash, and parse of `manifest.json`:** Read `manifest.json` bytes once per `inspect_integrity` call, compute the SHA-256 digest from those bytes, parse JSON once, and thread the parsed dict through `_check_revision`, `_validate_store_contents`, `_supporting_outcomes`, and remote store validation/sealing where applicable. Because `remote.py` currently relies on the second parse inside `_validate_store_contents` to enforce duplicate-key, `parse_constant`, UTF-8, and root-type checks, unifying remote manifest parsing around the shared strict parser ensures no validation check is lost when skipping the second parse.
2. **Fast duplicate-key detection with exact error fidelity:** Replace unconditional `_JSONObject` + `_materialize_json` path-tuple allocation on the happy path with a direct duplicate-key-checking `object_pairs_hook`, falling back to full dotted-path tracing only when a duplicate key is detected so `manifest.json:duplicate:<dotted.path>`, `manifest.json:syntax`, `manifest.utf8:manifest.json`, and `parse_constant` (`NaN`/`Infinity`) refusals remain identical.
3. **Single `_metadata` pass per validation:** Return validated metadata from `_validate_metadata` and thread it through `_validate_contents`, `_parse_annotations_metadata`, `_validate_series_partitions` (short-circuiting immediately when `partitions` is empty), `_validate_accumulated`, and `_parse_manifest`.
4. **Fix O(N^2) check in `InventorySnapshot.check`:** Reuse `member_set = set(members)` for `member_facts` membership validation.
5. **Cache compiled JSON-schema validators:** Cache validated `Draft202012Validator` instances per manifest schema variant (revision 11 and revision 12) instead of reloading and re-checking the schema file on each call.
6. **Preserve the request-bounded verification contract (`docs/design/observation-store-layout.md`):** Every `rr.fetch` still executes full lifecycle, closed-inventory, file-witness, `manifest.json` SHA-256 digest, JSON-schema, and semantic metadata validation with zero weakened checks and identical `ObservationStoreRefusedError` defect strings.

### Observable evidence of success (PR 2)

- Tests verify `inspect_integrity` reads and parses `manifest.json` once and runs `_metadata` Pydantic validation once per call (for both compiled v12 and accumulated v11 stores), and skips partition-series re-validation when `checked_partitions` is empty.
- Refusal-equivalence tests cover duplicate JSON keys (including nested dotted paths), invalid JSON syntax, `NaN`/`Infinity` constants, invalid UTF-8, schema violations, obsolete revisions, and metadata/inventory/outcome/issue/source-call defects, confirming identical `StoreRefusalKind` and defect strings.
- A benchmark on a `ca_eccc`-scale compiled store (15,000 series, 240 partitions) records before/after timing showing single `inspect_integrity` dropping from ~6–7 s to sub-second (~0.55–0.75 s on comparable hardware).
- All existing source-independent tests (`uv run --frozen pytest --logic-only`), store and remote-store tests, `uv run --frozen ruff check`, `uv run --frozen ruff format --check`, and `uv run --frozen ty check src` pass.

## Open to implementation

- Exact internal helper signatures for threading `(manifest_bytes, raw, metadata)` between `integrity.py`, `validation.py`, and `remote.py`.
- Whether to include an optional fast path inside `_metadata` that deduplicates identical `PhysicalFacts` and `SourceIdentity` dicts across `series` (worth an additional ~0.19 s on 15,000 series) or keep plain `SourceSeries.model_validate` for simplicity. If adopted, it must prove identical validation outcomes and error handling on every malformed input (extra keys, wrong types, invalid nested values, mismatched `source_unit_definition`).
