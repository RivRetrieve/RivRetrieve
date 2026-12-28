# First-Class Optional Credentials

- **Associated discussion issue:** [RivRetrieve/RivRetrieve#1639](https://github.com/RivRetrieve/RivRetrieve/issues/1639) (Effort 3 of Program [#1636](https://github.com/RivRetrieve/RivRetrieve/issues/1636); addresses the optional-key visibility feedback in [#1631](https://github.com/RivRetrieve/RivRetrieve/issues/1631))
- **Completion scope:** Implementing and merging this vision completes [#1639](https://github.com/RivRetrieve/RivRetrieve/issues/1639). It leaves [#1631](https://github.com/RivRetrieve/RivRetrieve/issues/1631) open (which also covers the `usgs_nwis` → `us_usgs` naming feedback handled in [#1645](https://github.com/RivRetrieve/RivRetrieve/issues/1645)).

## Outcome and motivation

Make declared `optional_credentials` work uniformly across runtime error diagnostics, maintainer observation capture, provider discovery (`rr.providers()`), `.env.example`, generated reference tables, Station Explorer, and user documentation.

`ProviderPlugin` and `ProviderDeclaration` already support `optional_credentials` alongside `required_credentials` (currently used by `usgs_nwis` for `USGS_API_KEY`), and `rr.fetch` / `rr.fetch_by_provider` / `rr.policy` already resolve optional keys from the process environment or working-directory `.env` and switch between `AuthTier.ANONYMOUS` and `AuthTier.KEYED`. However, every remaining surface still inspects only `required_credentials` or treats any declared `credential_headers` as a mandatory keyed credential:

1. An invalid optional key that triggers HTTP 401 or 403 produces a generic failure with no variable-name hint.
2. `rivretrieve._internal.record_observations` fails when an optional key is unset, selects `AuthTier.KEYED` even on keyless captures, and omits optional credential names from 401/403 diagnostics.
3. `rr.providers()`, `.env.example`, `scripts/generate_reference.py`, Station Explorer, and the main user guides hide `USGS_API_KEY` completely, making optional keys hard to discover and impossible to verify locally via `rr.providers()` (as surfaced by user feedback in [#1631](https://github.com/RivRetrieve/RivRetrieve/issues/1631)).

## Settled decisions

### 1. Public `rr.providers()` schema and `access` vocabulary
Update `rivretrieve.providers()` in `src/rivretrieve/_internal/discovery.py` (pre-1.0 breaking change targeting `0.4.0`):

- **Columns:** `provider_id` (`Utf8`/`String`), `required_credentials` (`List(Utf8)`), `optional_credentials` (`List(Utf8)`), `access` (`Utf8`/`String`).
  - `credentials` is renamed to `required_credentials` so the two credential columns are symmetric and match `ProviderPlugin` / `ProviderDeclaration` directly.
- **`access` status values:**
  - Provider declares neither required nor optional credentials: `"open"`.
  - Provider declares `required_credentials` (whether or not it also declares `optional_credentials`):
    - Any required variable absent: `"missing <comma-separated missing required names>"` (optional credentials never satisfy or unblock required credentials).
    - All required variables present: `"ready"`.
  - Provider declares `optional_credentials` only (no `required_credentials`):
    - No optional variable present: `"open (anonymous)"`.
    - At least one optional variable present: `"open (keyed)"`.
- Preserve existing resolution semantics: process environment takes precedence over working-directory `.env`; a blank value counts as absent (including a blank environment variable shadowing a non-blank `.env` value); `.env` is re-read per call; credential values are never returned; no network calls are made.
- Update the `providers()` NumPy docstring and every test/doc asserting the old `["provider_id", "credentials", "access"]` schema or `"open"` status for `usgs_nwis`.

### 2. Runtime HTTP 401/403 credential diagnostics
- Thread the active *supplied* credential variable names (never values) — required variables plus any actually present optional variables — from `discovery.py` (`fetch`, `fetch_by_provider`) and `_ProviderHandle` (`src/rivretrieve/_internal/registry.py`) into `drive(..., credential_names=...)`.
- When a provider returns HTTP 401 or 403 and an optional key was supplied (for example, an invalid `USGS_API_KEY`), `_source_failure_issue` emits the credential-rejection message (`... check USGS_API_KEY.`) and sets `details["credential_variables"]` to include it.
- When a provider returns HTTP 401 or 403 and *no* optional key was supplied (anonymous request), do not falsely claim a credential was rejected (no `"rejected the credential"` wording and no `details["credential_variables"]` for unsent keys).
- Preserve direct `_ProviderHandle.observations(...)` callers (such as unit tests that invoke handles without going through `discovery.fetch`) cleanly so they continue to work without regressions.

### 3. Maintainer observation recorder (`record_observations.py`)
Fix all three optional-credential defects in `src/rivretrieve/_internal/record_observations.py`:

- **Credential resolution:** In `main()`, resolve `required_credentials` strictly (fail with `FatalContractError` if unset or blank) and resolve `optional_credentials` permissively (omit when unset or blank, keeping process-environment-over-`--env-file` precedence where a blank env var shadows `--env-file`). Construct `CredentialHeader` bindings only for resolved non-empty variables. Preserve explicit `--credential-header` / `--credential-env` / `--credential-origin` CLI override support and strict `credential_exchange` resolution.
- **Auth tier selection:** Resolve `AuthTier` *after* resolving credentials in both `main()` and `record_observations()`, matching `discovery.py` precedence:
  - `AuthTier.KEYED` when credentials, a credential exchange, or explicit CLI credential options are supplied, or when the provider declares `required_credentials` (preserving keyed policy selection for direct Python API calls that supply a pre-authenticated `transport`);
  - `AuthTier.ANONYMOUS` when the provider declares `optional_credentials` without `required_credentials` and no key is supplied;
  - `AuthTier.PUBLIC` when no credentials are declared.
- **Error diagnostics:** Pass the active supplied credential variable names into `drive(..., credential_names=...)` instead of `declared.declaration.required_credentials` alone. In `main()`, pass the resolved variable names (or explicit `--credential-env`); on direct Python calls to `record_observations(..., credentials=...)` without explicit variable names, derive active variable names by matching supplied `CredentialHeader`s against `declared.declaration.credential_headers` (plus any required/exchange variables when applicable).

### 4. `.env.example` and declaration contract tests
- Update `.env.example` to include `USGS_API_KEY=""` clearly marked as optional, naming `usgs_nwis` and linking to the USGS API key documentation/signup URL (`https://api.waterdata.usgs.gov/docs/ogcapi/keys/` or signup link).
- Copying `.env.example` unchanged to `.env` must leave all variables (required and optional) unresolved (`no_nve` and `br_ana` stay `missing ...`, `usgs_nwis` stays `open (anonymous)`).
- Update `test_environment_template_matches_declared_credentials` in `tests/test_provider_declaration.py` to enforce 1:1 parity between active `.env.example` assignments and all declared `required_credentials` + `optional_credentials`, including provider ID, `https://` documentation link, and explicit optional labeling for optional keys.

### 5. Generated reference tables (`scripts/generate_reference.py`)
- Update `render_tables()` in `scripts/generate_reference.py` so the `Shipped software capabilities` table and its explanatory prose surface both required and optional credential variables (for example, showing `` `USGS_API_KEY` (optional) `` rather than `none` for `usgs_nwis`, while keeping `none` for providers with neither).
- Update `render_service_policies_table()` so any provider declaring `optional_credentials` without `required_credentials` emits `(AuthTier.ANONYMOUS, AuthTier.KEYED)` even if a service policy omits `anonymous_recommendations` (matching `discovery.py`'s `required_credentials` → `optional_credentials` → `PUBLIC` precedence).
- Regenerate `docs/_generated/reference-tables.md` (and verify `docs/request-policies.md` if affected) via `uv run python scripts/generate_reference.py`, keeping `scripts/generate_reference.py --check` and `tests/test_documentation.py` passing.

### 6. Station Explorer (`docs/scripts/generate_station_catalogue.py` and `web/station-explorer/`)
- Export `"optional_credentials": list(declaration.optional_credentials)` alongside `"credentials": list(declaration.required_credentials)` on each provider entry in `build_catalogue()`. Never export credential values.
- Keep wire format version `3`: keep `optional_credentials?: string[]` optional on the wire input type (for example `WireProvider` or `Provider` in `web/station-explorer/src/domain/types.ts` / `wire.ts`) so existing v3 test fixtures remain type-valid under `tsc --noEmit`, normalize missing `optional_credentials` to `[]` in `decodeCatalogue` (`web/station-explorer/src/catalogue/wire.ts`), and update `catalogue.test.ts` assertions to match the normalized decoded `Provider`.
- Update `formatPythonRequest` in `web/station-explorer/src/domain/pythonRequest.ts` to emit an explicit optional-credentials comment (for example `# "usgs_nwis" optional credentials: "USGS_API_KEY".`) and the `https://rivretrieve.github.io/usage/#supplied-credentials` link when a selected provider declares optional credentials (avoiding duplicate links if a provider has both required and optional credentials).
- Add/update tests in both `tests/test_station_catalogue_export.py` and `web/station-explorer/src/` (`pythonRequest.test.ts`, `catalogue.test.ts`).

### 7. User documentation
Update user-facing documentation to cover optional credentials consistently, following `docs/AGENTS.md` prose rules (factual voice, no em dashes, no rhetorical contrastive negation):
- `docs/usage.md` (`## Supplied credentials`): explain optional credentials alongside required ones (`usgs_nwis` accepts optional `USGS_API_KEY` for higher rate limits while working anonymously without it), update the `.env.example` description, and update the `providers()` description to reflect `required_credentials`, `optional_credentials`, and `"open (anonymous)"` / `"open (keyed)"`.
- `docs/request-policies.md`: explain that setting an optional credential in the environment or `.env` switches a dual-tier provider (such as `usgs_nwis.waterdata`) from `anonymous` to `keyed` automatically, linking to `usage.md#supplied-credentials`.
- `README.md`: update the credentials sentence before the `Providers and access` table to mention optional API keys, and update the `usgs_nwis` row's `Access` cell from `Open` to `Open (optional API key)`. (Do not hand-edit `docs/index.md`; it is gitignored and synced from `README.md` by `docs/hooks.py`.)
- `docs/examples/camels-us.md`: clarify alongside "no credentials required" that an optional `USGS_API_KEY` can be set for higher rate limits on larger multi-gauge downloads, linking to `../usage.md#supplied-credentials` and `../providers/usgs_nwis.md`.
- Review `docs/providers/usgs_nwis.md`, `docs/providers/br_ana.md`, and `docs/providers/no_nve.md` so any mentions of `rr.providers()` remain accurate with the updated schema and `access` strings.

## Scope boundaries and explicit exclusions

- **Do not rename `usgs_nwis` to `us_usgs`:** the rename and pure-WDFN cutover belong to [#1645](https://github.com/RivRetrieve/RivRetrieve/issues/1645). Keep `usgs_nwis` everywhere in this effort.
- **Do not redesign `ProviderPlugin` or `ProviderDeclaration`:** `required_credentials`, `optional_credentials`, `credential_headers`, and `credential_exchange` are already settled in [#1637](https://github.com/RivRetrieve/RivRetrieve/issues/1637) and validated in `_validate_shared_runtime_fields`.
- **Do not add new providers or migrate remaining providers off `_legacy_shim.py`:** Waves 1–5 belong to [#1640](https://github.com/RivRetrieve/RivRetrieve/issues/1640)–[#1644](https://github.com/RivRetrieve/RivRetrieve/issues/1644).
- **Do not weaken secret-handling invariants:** credential values must never appear in `rr.providers()`, `ObservationResult`, `Issue` messages/details, `Receipts`, `catalogue.json`, generated docs, or recordings.
- **Do not hand-edit gitignored build artifacts** such as `docs/index.md` or `docs/assets/station-explorer/`.

## Repository facts verified on `main` (`ac705c8c`)

- `usgs_nwis` is currently the only built-in provider declaring `optional_credentials=("USGS_API_KEY",)` (`src/rivretrieve/_internal/providers/usgs_nwis/declaration.py:130-131`), paired with `CredentialHeaderBinding("USGS_API_KEY", "X-Api-Key", ("https://api.waterdata.usgs.gov",))` and dual-tier `usgs_nwis.waterdata` service policy (`anonymous_recommendations` + `KEYED`/`ANONYMOUS` quotas).
- `src/rivretrieve/_internal/discovery.py` already resolves `(*handle.required_credentials, *handle.optional_credentials)` in `_resolve_credentials` (line 1981) and computes `AuthTier.KEYED` vs `AuthTier.ANONYMOUS` in `_provider_auth_tier` (lines 2008–2012) and `policy()` (lines 196–207).
- `src/rivretrieve/_internal/registry.py:357` currently passes `credential_names=self.required_credentials` to `drive()`.
- `src/rivretrieve/_internal/record_observations.py` currently sets `auth_tier = AuthTier.KEYED` whenever `declared.declaration.credential_headers` is non-empty (lines 107–113 and 321–324), passes `credential_names=declared.declaration.required_credentials` (line 199), and resolves every header binding strictly via `credential_value()` (lines 341–344).
- Renaming `rr.providers()`'s `credentials` column to `required_credentials` and adding `optional_credentials` affects existing test assertions across ~18 test files (`tests/test_discovery.py`, `tests/test_fetch.py`, `tests/test_public_credentials.py`, `tests/test_packaging_carries_catalogues.py`, and per-provider discovery/integration tests such as `test_ar_ina_discovery.py`, `test_au_bom_discovery.py`, `test_be_wal_discovery.py`, `test_co_ideam_public.py`, `test_de_rlp_catalogue.py`, `test_de_rlp_public.py`, `test_ee_est_discovery.py`, `test_es_aca_integration.py`, `test_es_cedex_catalogue.py`, `test_ie_opw_discovery.py`, `test_is_imo_catalogue.py`, `test_is_imo_integration.py`, `test_nl_rws_integration.py`, `test_se_smhi_discovery.py`). Check all occurrences with `git grep '"credentials"' tests/`.
- Station Explorer frontend tests run via `npm test` (`vitest run`) and type/build check via `npm run build` inside `web/station-explorer/`.
- `docs/hooks.py` runs `scripts/generate_reference.py --check` and `docs/scripts/metadata_fields.py --check` on docs builds and syncs `README.md` into gitignored `docs/index.md`.

## Observable evidence of success

- `rr.providers()` returns columns `["provider_id", "required_credentials", "optional_credentials", "access"]`:
  - Open providers without credentials report `([], [], "open")`.
  - Required-credential providers report `([vars...], [], "missing ...")` or `([vars...], [], "ready")`.
  - Optional-only providers (such as `usgs_nwis`) report `([], ["USGS_API_KEY"], "open (anonymous)")` when unset/blank and `([], ["USGS_API_KEY"], "open (keyed)")` when set via environment or `.env`.
  - Mixed required + optional providers report `"missing <required>"` if any required variable is absent and `"ready"` when all required variables are present.
- Live retrieval (`rr.fetch` / `rr.fetch_by_provider`) with a supplied optional key that gets HTTP 401 or 403 emits an error issue naming the optional variable (and populating `details["credential_variables"]`) without leaking the secret value; a keyless 401 or 403 does not claim a credential was rejected.
- `record_observations` (both Python API and `main()` CLI) succeeds for an optional-credential provider when the optional key is unset (using `AuthTier.ANONYMOUS` and sending no credential header), uses `AuthTier.KEYED` and sends the header when set, and includes the supplied optional variable name in 401/403 failure diagnostics.
- `.env.example` includes `USGS_API_KEY=""` labeled optional with docs link, passes `test_environment_template_matches_declared_credentials`, and leaves `usgs_nwis` at `"open (anonymous)"` when copied unchanged to `.env`.
- `scripts/generate_reference.py --check` passes and `docs/_generated/reference-tables.md` surfaces `USGS_API_KEY` as optional for `usgs_nwis`.
- `docs/scripts/generate_station_catalogue.py` exports `optional_credentials` in `catalogue.json` without values, and Station Explorer's `formatPythonRequest` emits an optional-credentials comment and docs link for providers with `optional_credentials`.
- User docs (`docs/usage.md`, `docs/request-policies.md`, `README.md`, `docs/examples/camels-us.md`, and affected provider pages) accurately describe optional credentials and pass documentation checks.
- All verification gates pass:
  - `uv run pytest --logic-only`
  - `uv run ruff format --check`
  - `uv run ruff check`
  - `uv run ty check src`
  - `uv run python scripts/generate_reference.py --check`
  - `npm test` and `npm run build` in `web/station-explorer` (if Node/npm dependencies are available in the workspace; report explicitly if blocked)

## Open to implementation

- Internal helper/parameter naming for threading active supplied credential names from `discovery.py` and `record_observations.py` through `_ProviderHandle` to `drive()`, and whether `_provider_auth_tier` is shared directly with `record_observations.py`.
- Exact table column layout in `scripts/generate_reference.py` (single `Credential variables` column tagging optional keys vs. separate `Required credentials` / `Optional credentials` columns).
- Exact comment wording and grouping in `.env.example` and `pythonRequest.ts`, provided optionality and documentation links remain explicit and tested.
