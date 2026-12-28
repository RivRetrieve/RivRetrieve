# Core Provider Plugin Attachment and Catalogue-Build Contracts

Associated issue: [RivRetrieve/RivRetrieve#1637](https://github.com/RivRetrieve/RivRetrieve/issues/1637) (Effort 1 of Program [RivRetrieve/RivRetrieve#1636](https://github.com/RivRetrieve/RivRetrieve/issues/1636)). Implementing this vision completes `#1637`; Program `#1636` continues through `#1638`–`#1646`.

## Outcome and why it matters

Decouple RivRetrieve’s core from hardcoded built-in provider rosters, folder-path lookups, and per-provider catalogue-build switchboards by introducing a clean, internal **two-surface provider plugin architecture**, validated end-to-end on **three real pilot providers** (`lt_lhmt`, `dk_vanda`, and `cl_dga`) while wrapping the remaining **40 built-in providers** in an isolated temporary compatibility shim so `main` stays green throughout Program `#1636`.

Today, adding or renaming a built-in provider touches five duplicated central rosters (two already drifted), four competing runtime catalogue-path lookups, hardcoded provider-specific branches in core modules, 694 absolute self-imports and 603 exact provider-ID literals inside provider packages, and a ~239-line grouped certification switchboard over 16 incompatible `build_catalogue` signatures. Landing this foundation now—before colleagues begin new provider ports and before `#1645` renames `usgs_nwis` to `us_usgs`—makes every future provider self-contained, conflict-free across parallel port PRs, and uniformly certifiable.

## Settled architectural decisions

1. **Internal-first two-surface plugin contract (`rivretrieve._internal`):**
   - Keep the plugin contract strictly internal pre-1.0, serving built-in providers and `#1638`’s upcoming synthetic test providers through the same attachment path. Do **not** expose a public third-party plugin API or freeze internal engine types (`SourceRequestPlanner`, `ProviderConfig`, `CatalogueStore`), while keeping the boundary clean enough that external entry points could be layered on post-1.0 without re-architecting.
   - Separate every provider plugin into **two decoupled surfaces** enforced by an AST import wall:
     - **Runtime surface (lazy-by-default):** Eagerly exposes only lightweight identity, coverage metadata (`countries: tuple[str, ...]`), credential declarations (preserving both `required_credentials` and `optional_credentials` ready for `#1639`), `service_policies`, provider kind (`LiveStages` | `BulkStore` | `CatalogueOnly`), and packaged catalogue locator. Heavy execution modules (`fetch`, `parse`, `config`, `bulk`, sidecar catalogue JSONs) resolve lazily only when observations or bulk operations execute.
     - **Maintainer / catalogue-build surface (strictly offline, never imported at runtime):** Exposes origin declarations (supporting 1..N partitioned maps such as `fr_hubeau`), station metadata fields and notice, custom metadata projection hooks, extra packaged catalogue files (e.g., `station_codes.json`, `monitoring_locations.json`), evidence consumer scopes + optional `archive_slug`, and uniform offline build/publish/certification hooks. Messy upstream capture/refresh workflows (`--live`, `--fixture`, `--capture-responses`, `--native-only`) remain provider-local outside the shared contract.
2. **Marker-gated auto-discovery (zero central provider roster):**
   - Replace `BUILTIN_PROVIDER_IDS` and all secondary central rosters with marker-gated auto-discovery over provider packages. Leftover non-plugin directories on disk (such as untracked `__pycache__`-only `jp_mlit/` and `za_dws/` folders) must be ignored safely.
   - Every runtime, origin-gate, acquisition-provenance, packaging, test, and documentation consumer must derive its provider list from this single source of truth so adding or renaming a provider touches zero central roster files and eliminates merge conflicts across parallel colleague port PRs.
3. **All public verbs route strictly through `_registry`:**
   - Remove direct `importlib.resources.files("rivretrieve._internal.providers").joinpath(provider, "catalogue", ...)` lookups and `BUILTIN_PROVIDER_IDS` allowlist gates from `discovery.py` (`describe`, `provenance`, `metadata`, `metadata_by_provider`, `metadata_fields`) and `export_bundle.py`, ensuring lazy default registration runs consistently on every entry point (including `metadata_fields`). Every public discovery, metadata, provenance, descriptor, bundle, selection, cache, and retrieval verb (`providers`, `policy`, `products`, `find`, `pick`, `series`, `metadata`, `metadata_by_provider`, `metadata_fields`, `describe`, `provenance`, `to_bundle`, `cache_status`, `clear_cache`, `audit_cache`, `recover_cache`, `fetch`, `fetch_by_provider`, `download`) must resolve packaged catalogues and provider capabilities through registered provider handles (working identically for built-in plugins and registered synthetic test plugins).
4. **Zero provider-specific exceptions in the new contract:**
   - The new plugin contract must carry **no** provider-specific schema keys, compatibility rules, or allowlists: exclude `publication_identity.py` keys, `jp_mlit` `store/compatibility.py` rules, dead `PublicArchiveAccess` (vestigial from retired Swiss Existenz), `_ProviderHandle._module`/`__getattr__` forwarding, and hardcoded provider-ID literals in core.
   - Leave legacy `PublicArchiveAccess` and `_ProviderHandle._module` runtime/test compatibility intact on legacy registration paths for `#1646` (and `#1638` test migration) to retire, rather than churning unrelated legacy tests in `#1637`. Similarly, preserve existing legacy provider exceptions only via isolated compatibility paths until their scheduled cleanup waves (`#1643` moves `private_source_verification.py` into `pl_imgw`; `#1644` moves `ExchangeSpec.ana()` into `br_ana` and retires the `acquisition_provenance.py` 3-provider `Literal`; `#1646` deletes shims, `publication_identity.py`, `store/compatibility.py`, `PROVIDER_COUNTRY`, and drifted rosters).
   - Keep restricted/private provenance integrity gated by reviewed `verification-evidence` receipts and structural validation rather than provider self-attestation or hardcoded Python provider literals.
5. **Uniform offline catalogue-build contract + shared offline publication CLI + committed-catalogue immutability:**
   - Unify offline catalogue building, origin-gate verification, descriptor/provenance validation, and publication behind one provider maintainer contract and one shared offline CLI runner, so migrated providers require zero branches in `tests/test_catalogue_origin_certification.py`, `tests/conftest.py`, `tests/_provenance.py`, and `tests/test_catalogue_descriptor.py`.
   - **Committed packaged `catalogue/*` files are immutable in `#1637`** (never regenerated from synthetic inputs without `RivRetrieve/verification-evidence`). Historical `CodeReference` records inside committed pilot `provenance.json` files (pointing to `origins.py` and `generate_catalogue.py` symbols) must continue validating cleanly under `tests/_provenance.py` without weakening provenance integrity, while newly published catalogues validate cleanly through the new plugin contract.
   - Maintain a thin delegating `generate_catalogue.py:main()` shim on migrated pilots where needed so external scripts in the private `verification-evidence` repository remain compatible until archive-side invocations are updated.
6. **Tooling & geographic metadata on the plugin + optional `archive_slug`:**
   - Declare lightweight coverage metadata (`countries: tuple[str, ...]` of ISO-3 country codes) on the plugin so `docs/scripts/coverage_map.py` derives country mappings from plugins (falling back to the legacy table only for unmigrated providers until `#1646`) and naturally supports future multi-country or transboundary agencies.
   - Support an optional `archive_slug` (defaulting to `provider_id`) on the maintainer contract so active `verification-evidence` paths can differ from a provider’s public ID if needed.
7. **Self-contained provider packages (1-string rename):**
   - Inside every migrated pilot package, replace all absolute self-imports (`from rivretrieve._internal.providers.<pid>...`) with relative imports (`from .config import ...`) and consolidate repeated provider-ID literals around a single local identity constant.
   - Update `tests/test_provider_architecture_contracts.py` so its AST import-wall walker resolves **relative imports** (`node.level > 0`) as well as absolute imports, ensuring relative imports cannot bypass the runtime-vs-maintainer boundary.
8. **Three real pilots (`lt_lhmt`, `dk_vanda`, `cl_dga`) + permanent core contract tests:**
   - Expanded from the original 2 pilots in `#1637` to **3 pilots** by adding **`cl_dga`** (`BulkStore`), eliminating throwaway synthetic bulk tests and shrinking Wave 1 (`#1640`) from 11 providers to 10:
     - **`lt_lhmt`:** `LiveStages` + `SharedParseProvider` (`parse_group`), archive-rooted (historically committed) `native.parquet`, handwritten `AcquisitionProvenance`, IP quotas, HTTP 404 → `NO_OBSERVATIONS`.
     - **`dk_vanda`:** `LiveStages` + hybrid 1:N stage variants, `selection.json` + `RetainedInputReceipt`, observation `AnnotationSchema`, scoped station metadata, Pyproj UTM32N→WGS84 CRS (and eliminates `dk_vanda`’s and `pe_senamhi`’s silent omission from `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`).
     - **`cl_dga`:** `BulkStore` (`config_loader`, multi-artifact `download`, `compile`, `StoreRoot`), `selection.json` + `RetainedInputReceipt`, custom `station_metadata` + `metadata_field_catalog`, custom `ChileUnsignedDmsConversion` (compact 6-module package + empty `__init__.py`).
   - Keep **permanent** core contract tests covering capabilities not exercised by the three pilots: `CatalogueOnly`, required/optional/exchange credentials, multi-origin partitioned maps, extra verified packaged JSON files (`station_codes.json` / `monitoring_locations.json`), `archive_slug` overrides, and stale non-plugin directory immunity.

## Repository facts established during investigation

- **Central rosters & drift (five central lists, two drifted):**
  - `src/rivretrieve/_internal/provider_manifest.py` (`BUILTIN_PROVIDER_IDS`, 43 providers; also imported by `docs/scripts/generate_station_catalogue.py` and `scripts/generate_reference.py`).
  - `src/rivretrieve/_internal/catalogue_origins.py:521-567` (`ORIGIN_GATE_ENROLLED_PROVIDERS`, 43).
  - `src/rivretrieve/_internal/catalogues/artifact.py:59-103` (`ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`, **41 — drifted: missing `dk_vanda` and `pe_senamhi`** despite both shipping full v4 provenance).
  - `docs/scripts/coverage_map.py:30-74` (`PROVIDER_COUNTRY`, 43).
  - `tests/test_packaging_carries_catalogues.py:39-81` (`_PROVENANCE_PROVIDER_IDS`, **41 — drifted: missing `fi_syke` and `si_arso`**).
  - `src/rivretrieve/_internal/providers/` is an implicit PEP 420 namespace package (no `__init__.py`) and currently contains two untracked `__pycache__`-only directories (`jp_mlit/`, `za_dws/`).
- **Competing runtime catalogue lookups & registry bypasses:**
  - `src/rivretrieve/_internal/discovery.py:106-110` (`describe`) and `:878-882` (`provenance`) hard-gate on `BUILTIN_PROVIDER_IDS` and read `files("rivretrieve._internal.providers").joinpath(provider, "catalogue", ...)` without calling `_ensure_default_providers_registered()`.
  - `src/rivretrieve/_internal/discovery.py:933-939` (`_catalogue_dir_for_provider`) checks `files("rivretrieve._internal.providers")` *before* `_registry`, whereas `src/rivretrieve/_internal/export_bundle.py:627-644` (`_resolve_provenance_files`) checks `_registry` first and falls back to `BUILTIN_PROVIDER_IDS`.
  - `src/rivretrieve/_internal/discovery.py:1248` (`metadata_fields(None)`) iterates `BUILTIN_PROVIDER_IDS` and ignores non-builtin registered providers.
- **Lazy-loading validation gap:**
  - `register_lazy_manifest` (`src/rivretrieve/_internal/providers/registration.py:402-460`) skips `_validate_live_stages_contract` and `_validate_bulk_store_contract` when loaders are lazy; those checks currently run only in eager `load_manifest`.
- **Intra-provider coupling (AST audit of all 43 packages):**
  - 0 relative imports; 694 absolute self-imports (`lt_lhmt`: 15, `dk_vanda`: 13, `cl_dga`: 14).
  - 3,677 non-docstring code literals containing `<pid>`, including 603 exact `== "<pid>"` literals.
  - Only 1 cross-provider import across the entire codebase (`fr_hydroportail/generate_catalogue.py` → `fr_hubeau/generate_catalogue.py`, build-time only; addressed in `#1644`).
- **Catalogue-build fragmentation, provenance `CodeReference`, and AST guard invariants:**
  - 16 distinct `build_catalogue` signatures, 8 `write_catalogue` signatures, and 16 `main()` CLI flag sets across 4 eras (`selection.json` [26], retained without `selection.json` [5], archive-rooted historically committed `native.parquet` [6], bespoke ledgers/multi-origin [6]).
  - `tests/test_catalogue_origin_certification.py:105-343` (~239-line grouped `_adapter` switchboard) and `:2147-2361` (215-line CLI argv builder), `tests/conftest.py:551-647`, `tests/_provenance.py:190-519`, and `tests/test_catalogue_descriptor.py:49-105` hardcode per-provider dispatch, extra files (`station_codes.json`, `monitoring_locations.json`), and origin constant names.
  - `src/rivretrieve/_internal/catalogues/descriptor.py:211-215` hardcodes `"monitoring_locations.json"` and `"station_codes.json"` as the only allowed extra files; making extra packaged files declarative on the plugin/catalogue build contract removes that hardcoding cleanly.
  - `src/rivretrieve/_internal/catalogues/inputs.py:171,190`, `src/rivretrieve/_internal/catalogues/publication.py:437,492`, and `tests/_provenance.py:258,276-286` currently assert exact `src/rivretrieve/_internal/providers/<pid>/generate_catalogue.py` / `origins.py` paths and symbol names in `build_inputs.declarations` and committed `provenance.json` (executed during `--logic-only`).
  - `tests/test_provider_architecture_contracts.py:191-208` (`test_runtime_engine_has_no_provider_id_switch`) AST-scans all `src/rivretrieve/**/*.py` outside `providers/<pid>/` for any `ast.Compare`/`ast.Match` referencing a built-in provider ID; the temporary shim for the 40 unmigrated providers must satisfy this guard without weakening it.
- **Unused/vestigial registration code:**
  - `PublicArchiveAccess` (`registration.py:203-220`) has zero built-in users since retired Swiss Existenz (`55a3ef1b`).
  - `_ProviderHandle._module` / `__getattr__` forwarding (`registry.py:108,544-556`) has zero built-in users (still asserted by legacy registry/contract tests until `#1638`/`#1646`).
  - `CatalogueOnly` currently has zero built-in users but is a documented first-class mode in `docs/architecture.md:43-45` and must remain supported.

## Scope boundaries and explicit exclusions

- **In scope (`#1637`):**
  - Core plugin attachment, marker-gated auto-discovery, lazy-by-default registration, and `_registry`-routed public verbs (`discovery.py`, `export_bundle.py`, `registry.py`, `catalogues/`).
  - Unified offline maintainer / catalogue-build & certification contract + shared offline publication CLI.
  - End-to-end migration of the 3 pilots (`lt_lhmt`, `dk_vanda`, `cl_dga`) onto the new contracts (with relative imports, 1 ID constant, declarative `countries`, zero switchboard entries).
  - Isolated temporary compatibility shim wrapping the remaining 40 unmigrated providers so all existing runtime, packaging, doc-script, and certification paths stay green.
  - Permanent core contract tests (including relative-import AST wall enforcement, `CatalogueOnly`, credential modes, multi-origin maps, extra packaged files, `archive_slug`, and stale-directory immunity).
- **Explicitly excluded (owned by sibling Efforts in Program `#1636`):**
  - Migrating the remaining 40 providers (`#1640`–`#1645`; note `#1640` drops `cl_dga`).
  - Re-architecting shared engine/store tests off real providers or moving `boundary_probes.py` (`#1638`).
  - Fixing optional-credential error handling, capture, and docs (`#1639`, though `#1637` must preserve `optional_credentials` cleanly on the new plugin contract).
  - Moving `private_source_verification.py` (`#1643`) or `ExchangeSpec.ana()` / retiring the `acquisition_provenance.py` 3-provider `Literal` (`#1644`).
  - Renaming `usgs_nwis` to `us_usgs` (`#1645`).
  - Deleting temporary shims, legacy switchboards, `publication_identity.py`, `store/compatibility.py`, dead scripts, and updating `docs/maintenance/provider-ports.md` (`#1646`).
  - Any runtime alias layer or backwards compatibility for saved caches, bundles, or `series_id` hashes.

## Best-of-N framing: frozen criteria vs. open design space

This Effort is well-suited to **Best-of-N** implementation (`N = 3` isolated candidates) because the architectural invariants are strictly checkable while the Python contract ergonomics admit genuinely distinct, clean designs.

### Mandatory disqualification bar (candidates failing any item are disqualified)

1. **Zero core provider-ID coupling on new paths:** Core runtime (`discovery.py`, `export_bundle.py`, `registry.py`, plugin discovery/loading) and the new maintainer/certification dispatch contain zero provider-ID switches and zero hardcoded `providers/<id>/` path lookups, satisfying `test_runtime_engine_has_no_provider_id_switch` without weakening it. All public verbs (`providers`, `policy`, `products`, `find`, `pick`, `series`, `metadata`, `metadata_by_provider`, `metadata_fields`, `describe`, `provenance`, `to_bundle`, `cache_status`, `clear_cache`, `audit_cache`, `recover_cache`, `fetch`, `fetch_by_provider`, `download`) route through `_registry`.
2. **Strict lazy discovery & AST-verified runtime/maintainer import wall:** Importing and running discovery verbs (`providers`, `policy`, `products`, `find`, `metadata`, `metadata_fields`, `describe`, `provenance`) never imports observation `fetch`/`parse`/`config`/`bulk` modules or maintainer/catalogue-build modules. AST contract tests enforce this across both absolute and relative imports.
3. **Single auto-discovered roster truth:** Marker-gated discovery finds all built-in providers automatically, ignores non-plugin/stale `__pycache__`-only directories, and drives runtime, origin-gate, acquisition-provenance, packaging (`test_packaging_carries_catalogues.py`), and doc-script (`coverage_map.py`, `generate_station_catalogue.py`) lookups with zero newly introduced secondary lists. `dk_vanda`, `pe_senamhi`, `fi_syke`, and `si_arso` are no longer silently skipped by drifted provenance/packaging lists.
4. **3-pilot self-containment, committed-catalogue immutability, & switchboard exit:** `lt_lhmt`, `dk_vanda`, and `cl_dga` attach and certify natively through the new two-surface contracts with zero legacy switchboard branches in `test_catalogue_origin_certification.py`, `conftest.py`, `_provenance.py`, and `test_catalogue_descriptor.py`, zero absolute self-imports, and a single local provider-ID constant. Committed `catalogue/*` files remain unmodified, and historical `CodeReference` validation in `tests/_provenance.py` passes without weakening provenance checks.
5. **Isolated removable shims & logic-only round-trip proof:** The temporary shim layer for the 40 unmigrated providers is cleanly bounded so `#1646` can delete it without modifying core dispatch or migrated plugins. Because archive-backed certification tests are deselected under `--logic-only`, candidates must include logic-only fixture/mock-archive round-trip tests that genuinely execute the new maintainer contract, `catalogue_build_inputs`, `historical_source_provenance`, and shared offline publication CLI end-to-end.
6. **Full available verification gates green:** `uv run pytest --logic-only`, `uv run ruff check`, `uv run ruff format --check`, and `uv run ty check src` all pass (preserving `tests/typecheck/nominal_window_misuse.py` untouched). Genuine retained-evidence certification (without `--logic-only`) must be explicitly reported as blocked in workspaces lacking `RivRetrieve/verification-evidence` (never weakened or substituted).

### Acceptance criteria for selecting the winning candidate

Among candidates that pass the disqualification bar, prefer the design that scores best on:
- **Simplicity & contributor ergonomics:** How effortless and obvious it is for a colleague porting a new provider (or `#1640`–`#1645` agents migrating 40 providers) to implement both surfaces cleanly with minimal boilerplate.
- **Type safety & explicit contracts:** Crisp static typing (`ty check src`), clear failure messages (`FatalContractError`) on malformed plugin declarations or lazy stage contract violations, and zero magic string conventions where typed structures fit better.
- **Clean `#1638` / `#1639` readiness:** How naturally `#1638`’s synthetic test plugins can register/deregister through the exact same plugin interface and `#1639` can consume declared required/optional credentials uniformly.
- **Minimal shim footprint:** Smallest, cleanest temporary compatibility boundary for the 40 unmigrated providers.

### Explicitly open to Best-of-N implementation

- Exact Python representation of the two-surface plugin contract (frozen dataclasses vs. `Protocol`s vs. factories; single descriptor vs. separate runtime/maintainer modules/objects).
- Exact marker-gated discovery and resource-loading mechanism (`pkgutil` vs. `importlib.resources` vs. directory/module probe; `Traversable` vs. `Path` for packaged catalogues).
- Exact offline catalogue-build/publish abstraction (two-phase `prepare`/`publish` vs. declarative `CatalogueBuildSpec` adapter) and shared offline CLI invocation interface.
- Provider-internal module naming (`plugin.py` vs. `declaration.py` + `catalogue_build.py`, etc., while preserving compatibility with historical `origins.py`/`generate_catalogue.py` `CodeReference` entries in committed pilot catalogues) and temporary shim organization.

## Externally observable evidence of success

1. **Discovery & public verbs through `_registry`:** All public verbs (`providers`, `policy`, `products`, `find`, `pick`, `series`, `metadata`, `metadata_by_provider`, `metadata_fields`, `describe`, `provenance`, `to_bundle`, cache verbs, `fetch`, `fetch_by_provider`, `download`) succeed for the 3 migrated pilots, all 40 shimmed providers, and a dynamically registered synthetic plugin (without that synthetic ID appearing in any built-in list or `providers/` directory).
2. **Lazy-loading & import-wall proof:** Running discovery verbs in a fresh process does not load any provider’s `fetch`, `parse`, `bulk`, `config`, `origins`, or `generate_catalogue` modules; AST tests verify transitive runtime isolation across both absolute and relative imports.
3. **3-pilot end-to-end validation (`lt_lhmt`, `dk_vanda`, `cl_dga`):**
   - Live (`lt_lhmt`, `dk_vanda`) and compiled-store (`cl_dga`) observation paths, metadata, descriptors, provenance, and `coverage_map` country resolution work via the new plugin contract.
   - Offline origin-gate, descriptor, provenance, and rebuild certification dispatch automatically via the new maintainer contract with zero per-provider switchboard entries for the 3 pilots, verified in `--logic-only` via fixture/mock-archive round-trip tests covering the maintainer contract, `catalogue_build_inputs`, `historical_source_provenance`, and shared offline publication CLI end-to-end.
   - Renaming a pilot’s single ID constant (in an isolated test) changes its identity without hunting through duplicated literals or absolute self-imports.
4. **Permanent core contract tests:** Logic-only tests pass for `CatalogueOnly`, required/optional/exchange credentials, multi-origin partitioned maps, declarative extra packaged JSON files, `archive_slug` resolution, lazy stage contract validation, and ignoring stale `__pycache__`-only directories under `providers/`.
5. **Repository quality gates:** `uv run pytest --logic-only`, `uv run ruff check`, `uv run ruff format --check`, and `uv run ty check src` pass cleanly. Genuine retained-evidence certification (running `tests/test_catalogue_origin_certification.py` without `--logic-only`) is reported as blocked when `RivRetrieve/verification-evidence` is unavailable, and must be executed when archive access is available.

## Material risks and uncertainties

- **Private `verification-evidence` repository coupling:** The private archive repository (`RivRetrieve/verification-evidence`) is not checked out in this workspace, so ~145 evidence-backed certification tests in `tests/test_catalogue_origin_certification.py` are deselected under `--logic-only`. Its coordinator (`verify.py`) or documentation may also invoke `src/rivretrieve/_internal/providers/<pid>/generate_catalogue.py` CLIs or verify `CodeReference` entries in committed `provenance.json` (`catalogues/inputs.py:171,190`, `catalogues/publication.py:437,492`, `tests/_provenance.py:258,276-286`). The winning implementation must preserve thin delegating CLI entrypoints on the 3 pilots if needed, keep committed `catalogue/*` untouched, and reconcile `CodeReference` validation cleanly without weakening provenance integrity.
- **Namespace package & wheel packaging:** `src/rivretrieve/_internal/providers/` has no `__init__.py` and `pyproject.toml` uses `uv_build` with `source-exclude` / `wheel-exclude` rules for `native.parquet`. Marker-gated auto-discovery must work identically in editable checkouts and built wheels/sdists (verified by packaging tests).
- **Program `#1636` / `#1640` tracking alignment:** Issue `#1636`, `#1637`, and `#1640` currently list 2 pilots (`lt_lhmt`, `dk_vanda`) and place `cl_dga` in Wave 1 (`#1640`). Once `#1637` lands with 3 pilots, `#1640`’s scope reduces from 11 providers to 10.
