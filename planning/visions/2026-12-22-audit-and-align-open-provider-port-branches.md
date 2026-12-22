# Audit and align open provider-port branches (`it_sir`, `se_smhi`, `de_niwis`, `es_cedex`)

- **Associated issue:** [RivRetrieve/RivRetrieve#1589](https://github.com/RivRetrieve/RivRetrieve/issues/1589)
- **Program:** [RivRetrieve/RivRetrieve#1588](https://github.com/RivRetrieve/RivRetrieve/issues/1588)
- **Follow-up Step 8 review and merge Effort:** [RivRetrieve/RivRetrieve#1590](https://github.com/RivRetrieve/RivRetrieve/issues/1590)
- **Related tracking issues:** [RivRetrieve/RivRetrieve#969](https://github.com/RivRetrieve/RivRetrieve/issues/969) (package-wide station-metadata numeric placeholder handling), [RivRetrieve/RivRetrieve#1576](https://github.com/RivRetrieve/RivRetrieve/pull/1576) (core-engine isolation rule), [RivRetrieve/RivRetrieve#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) (provider ports tracker; updated in `#1590`, not here)
- **Precedent pattern:** [RivRetrieve/RivRetrieve#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432) -> [RivRetrieve/RivRetrieve#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) (under Program `#1423`)
- **Verified starting baselines:**
  - `RivRetrieve` `origin/main` at `4c5b49b3bca7324b302fe9ed9baab537ac2143f4` (38 built-in providers)
  - `RivRetrieve/verification-evidence` `origin/main` at `48ab34d2f53d393d52b41bd4429dd6239498df44`
- **Completion statement:** Completing Steps 1–7 retracing, alignment fixes, `verification-evidence` declaration/native updates, local quality gates, and controlled `verify.py` verification across all four in-scope `port/<provider>` branches, posting factual numeric-sentinel findings on [#969](https://github.com/RivRetrieve/RivRetrieve/issues/969), and recording per-port readiness notes on [#1590](https://github.com/RivRetrieve/RivRetrieve/issues/1590) completes [#1589](https://github.com/RivRetrieve/RivRetrieve/issues/1589). Publishing this vision leaves `#1589` open.

## Problem and desired outcome

Four open provider-port pull requests (`it_sir`, `se_smhi`, `de_niwis`, `es_cedex`) already have Format v4 catalogues and merged `declarations/<provider>/station_metadata.json` files in `RivRetrieve/verification-evidence`, and have received colleague Step 8 review. However, three of the four branches are 201–208 commits behind `main` with merge conflicts, and auditing all four against current `main` (`4c5b49b3`) and `docs/maintenance/provider-ports.md` surfaced concrete alignment gaps: missing provenance enrollment (`se_smhi`), missing `StationMetadataField` descriptions/reference URLs (`de_niwis`), curated `extra=True` boundary discrepancies (`de_niwis`, `it_sir`), ad-hoc build-time numeric sentinel masking (`it_sir`, `se_smhi`) that diverges from `main`'s uniform verbatim-preservation contract ahead of `#969`, stale `docs/assets/coverage-map.png` renders (`se_smhi`, `es_cedex`), and a pre-`#1576` shared-engine addition (`es_cedex`).

**Desired outcome:** Bring all four `port/<provider>` branches cleanly up to date with `main`, retrace Steps 1–7 of `docs/maintenance/provider-ports.md` on each branch, resolve every alignment gap across `RivRetrieve/verification-evidence` and `RivRetrieve`, pass all local quality gates and controlled `verify.py` checks against merged archive revisions, and hand off four verified, conflict-free branches to [#1590](https://github.com/RivRetrieve/RivRetrieve/issues/1590) for final Step 8 review and sequential merge onto `main` (toward 42 built-in providers before `v0.3.0`).

## Scope boundaries and explicit exclusions

### In scope (strictly these four open ports)

| Port | Branch / Open PR | Step 8 / Port issue | Verified branch head (vs `origin/main` `4c5b49b3`) |
|---|---|---|---|
| `it_sir` | `port/it-sir` / [#1585](https://github.com/RivRetrieve/RivRetrieve/pull/1585) | [#1521](https://github.com/RivRetrieve/RivRetrieve/issues/1521) / [#361](https://github.com/RivRetrieve/RivRetrieve/issues/361) | `289b6a9a7129c1f04e0728b30ab93156cf085f24` (2 behind, 27 ahead, `CLEAN`) |
| `se_smhi` | `port/se-smhi` / [#1570](https://github.com/RivRetrieve/RivRetrieve/pull/1570) | [#1491](https://github.com/RivRetrieve/RivRetrieve/issues/1491) / [#359](https://github.com/RivRetrieve/RivRetrieve/issues/359) | `5d2070eb173b8a35402b888ad19d0bf8e928049e` (201 behind, 14 ahead, `CONFLICTING`) |
| `de_niwis` | `port/de-niwis` / [#1511](https://github.com/RivRetrieve/RivRetrieve/pull/1511) | [#1444](https://github.com/RivRetrieve/RivRetrieve/issues/1444) / [#1375](https://github.com/RivRetrieve/RivRetrieve/issues/1375) | `918ffd249ef41512ca9299d610c2b97ad612b730` (208 behind, 15 ahead, `CONFLICTING`) |
| `es_cedex` | `port/es-cedex` / [#1540](https://github.com/RivRetrieve/RivRetrieve/pull/1540) | [#1458](https://github.com/RivRetrieve/RivRetrieve/issues/1458) / [#341](https://github.com/RivRetrieve/RivRetrieve/issues/341) | `f0c22d6209cfbedd0e46f4e9dbf382ba64fe4b8c` (202 behind, 25 ahead, `CONFLICTING`) |

### Explicit exclusions

- **Do not merge any `port/<provider>` branch into `main`**, tick tracker [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870), or close Step 8 / parent provider issues in this Effort; those belong to [#1590](https://github.com/RivRetrieve/RivRetrieve/issues/1590).
- **Out-of-scope ports and work:** `es_aca` (`#542`, still in Steps 6–8 on `port/es-aca`), `#1411`, `#1483`, designing the package-wide sentinel mechanism (`#969`, to be addressed separately before `v0.3.0`), and cutting the `v0.3.0` release.
- **No new live captures:** Reuse retained original captures in `RivRetrieve/verification-evidence` without taking fresh live station or observation captures (note in particular that `es_cedex`'s `ceh.cedex.es` has an upstream DNSSEC `SERVFAIL` note on validating resolvers).

## Settled decisions and cross-port policy

Follow `docs/maintenance/provider-ports.md`, `docs/maintenance/evidence.md`, `docs/AGENTS.md`, and `verification-evidence/docs/station-metadata-review.md`.

### 1. Branch, archive, and handoff workflow

- **Target `port/<provider>` branches:** Land each port's public alignment changes on its existing `port/<provider>` branch (merging current `origin/main` cleanly; preserve merge history and **never squash** PRs whose catalogue provenance references their own commits).
- **Archive first:** Whenever a port's `declarations/<provider>/station_metadata.json`, `native.parquet` collection, or archive test bindings change, land the `verification-evidence` update via reviewed archive PR first so packaged public catalogue provenance pins merged archive revisions.
- **Independent branch counts:** Because each `port/<provider>` branch stays independent until sequential merge in `#1590`, each aligned branch's docs and tests should reflect `main`'s 38 built-in providers plus that one port (`39` total; update country/live/bulk counts accurately for that port).
- **Handoff to `#1590`:** Append concise per-port alignment and controlled-verification readiness notes to [#1590](https://github.com/RivRetrieve/RivRetrieve/issues/1590) recording the aligned branch SHA, merged `verification-evidence` SHA, exposed extra fields, `verify.py` summary, and any caveats for Step 8 merge.

### 2. Uniform verbatim numeric station-metadata policy (aligned with `main` pending `#969`)

- All 38 built-in providers on `main` preserve agency-published numeric station-metadata values verbatim in core and extra columns until `#969` introduces a single library-wide sentinel design before `v0.3.0`.
- **Revert build-time numeric metadata sentinel masking** on `it_sir` and `se_smhi`:
  - **`it_sir` (`quota`):** Stop masking `quota == 0.0` (61 stations) to `null` in `it_sir/generate_catalogue.py` (drop ad-hoc `quota_raw` masking split); preserve published `quota` verbatim in `native.parquet` and core `elevation_m`.
  - **`se_smhi` (`catchmentSize` and `catchmentNumber`):** Stop masking `catchmentSize <= 0.0` (203 rows with `-9999.0` and 1 row at station `90050` with `0.0`) and `_SENTINEL_MISSING_INT` (`-9999`) on `catchmentNumber` (currently 0 nulls) to `null` in `se_smhi/generate_catalogue.py` (drop ad-hoc `catchmentSize_raw` / `catchmentNumber_raw` masking splits); preserve published numeric values verbatim in `native.parquet`, core `drainage_area_km2`, and `catchmentNumber`.
- Rebuild `native.parquet` offline from retained archive captures in `verification-evidence` for both ports, update `declarations/<provider>/station_metadata.json`, rebuild their Format v4 packaged catalogues, and state the known numeric sentinels prominently in `STATION_METADATA_NOTICE`, `StationMetadataField.description`, and `docs/providers/<provider>.md` (especially `se_smhi`'s 203 `-9999.0` drainage-area rows).
- Post concise factual sentinel findings for `it_sir` and `se_smhi` (and `de_niwis.bemerkung == '0'` if confirmed as a source placeholder) on [#969](https://github.com/RivRetrieve/RivRetrieve/issues/969).
- **Keep spatial coordinate masking on `stations.parquet` intact:** Do **not** revert coordinate nulling for `se_smhi`'s 6 inactive `(0.0, 0.0)` stations (confirmed absent by empty `;;` fields in SMHI CSV headers) or `it_sir`'s 3 `(43.0, 11.0)` placeholders. Spatial coordinates in `stations.parquet` are separate from station-metadata numeric columns in `#969`.

### 3. Curated `extra=True` station-metadata decisions

- **Withhold `de_niwis` URL columns (`urlInstitution`, `urlBetreiber`, `urlMessstelle`):** Static offline catalogues should not ship webpage URLs prone to link rot (zero providers on `main` expose URL columns, and `institution`/`betreiber` already carry the authority names). Record all three in `withheld_fields` with concrete reasons in `declarations/de_niwis/station_metadata.json`.
- **Withhold `it_sir.gc`:** GeoServer WFS attribute `gc` (5 opaque codes `GCVS`, `GCTN`, `GCVI`, `GCTS`, `GCVC`) has no published agency definition or lookup table (`description=None`, `reference_url=None`). Record it in `withheld_fields` per `#1432`'s unexplained-code rule.
- **Keep `de_niwis.bemerkung`:** Inspection of `station_metadata.parquet` (107 non-null rows, 58 unique values) shows substantive hydrological regulation and hydrometric-break caveats (dam/weir control, impoundment, macrophyte growth, mine dewatering, gauge rebuilds). Verify zero personal data across all 58 unique values during implementation; if any value contains PII, escalate rather than exposing PII.
- **Keep `es_cedex` `comentario` and `observ1`:** Inspection of `station_metadata.parquet` (597 / 543 non-null rows, 132 / 184 unique values, 53 KB Parquet) shows hydrological-day (`8 A 8`), interruption, provisional-year, and rating-curve reliability alerts. Because `es_cedex` is a ~461 MB bulk provider, keeping these columns in offline `rr.metadata(..., extra=True)` lets users screen stations before downloading (alongside `es_cedex.series` annotations), matching `uk_ea` (`statusReason`, `dataQualityMessage`) and `it_piemonte` (`note`) on `main`. Verify zero personal data across all unique values during implementation.

### 4. Shared-engine grandfathering and resolved findings

- **`es_cedex` host-scoped `tls_ciphers` one-time grandfathering:** Inspection of PR `#1540`'s diff in `src/rivretrieve/_internal/request_policy.py` and `src/rivretrieve/_internal/transport.py` confirms the design is well-scoped and sound: strict ASCII cipher-list validation forbidding `@SECLEVEL=0/1`, requiring an `https://` origin, excluded from caller override dataclasses (`ServicePolicyOverride` / `RequestPolicy`), mounted only on declared `https://` `host_origins` via `_HostTlsHttpAdapter` with `TLSv1.2+`, `CERT_REQUIRED`, `check_hostname=True`, and covered by unit tests in `tests/test_request_policy.py` and `tests/test_internal_transport.py`. Per Program `#1588`, grandfather this change inside `port/es-cedex` as a one-time exception since `#1540` predates `#1576` (verify `ty check src` and tests cleanly on current `main`).
- **`es_cedex` doc diffs are legitimate, not stray:** `docs/reference.md` adds `tls_ciphers` to `EffectiveServicePolicy` members, `docs/usage.md` adds `es_cedex` to the bulk-store provider list, and `docs/assets/coverage-map.png` shades `ESP` (just needs regeneration against current `main`).
- **`se_smhi` elevation question resolved:** Both `se_smhi/origins.py` and `declarations/se_smhi/station_metadata.json` establish that SMHI HydroObs does not publish station elevation (confirmed by `hydroobs_v1.xsd` and `explorehydroobs`). Keep `elevation_m` unmapped; the mention of elevation in PR `#1570`'s summary is a PR-body typo only (update the PR summary when convenient).

## Per-port alignment checklists (Steps 1–7 retrace)

For **every** port, retrace Steps 1–7 of `docs/maintenance/provider-ports.md` after merging `origin/main`: verify Step 1 terms/licence `exact_text` parity, Step 2 v4 catalogue/provenance/metadata fields, Step 3 series identity & physical facts & annotations, Step 4 retrieval/planner contracts & failure isolation, Step 5 lazy `declaration.py` & registration & `TID251` compliance & shared test registries, Step 6 verification suites, and Step 7 user documentation & generated tables.

### 1. `it_sir` (`port/it-sir`, PR `#1585`, Step 8 `#1521`)

- Merge current `origin/main` (`4c5b49b3`; 2 commits behind: `#1586`).
- Remove `gc` from `STATION_METADATA_FIELDS` in `origins.py` and move it to `withheld_fields` in `verification-evidence` `declarations/it_sir/station_metadata.json`.
- Revert `quota == 0.0` sentinel masking in `it_sir/generate_catalogue.py` so `quota` preserves raw agency floats verbatim; regenerate `native.parquet` offline from retained captures in `verification-evidence`, update `declarations/it_sir/station_metadata.json` (removing `quota_raw` split and documenting the 61 `0.0` values verbatim), rebuild the v4 packaged catalogue, update `STATION_METADATA_NOTICE`, `quota` `description`, and `docs/providers/it_sir.md`, and post factual `0.0` elevation findings on `#969`.
- Verify zero shared-engine diffs, `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS` enrollment (already present), Steps 1–7 contracts, regenerated docs, and controlled `verify.py`.

### 2. `se_smhi` (`port/se-smhi`, PR `#1570`, Step 8 `#1491`)

- Merge current `origin/main` (`4c5b49b3`; 201 commits behind, resolve shared-registry, doc, and map conflicts).
- Enroll `"se_smhi"` in `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS` in `src/rivretrieve/_internal/catalogues/artifact.py`.
- Revert numeric station-metadata sentinel masking in `se_smhi/generate_catalogue.py` (`catchmentSize <= 0.0` and `catchmentNumber == _SENTINEL_MISSING_INT`) while keeping `stations.parquet` `(0.0, 0.0)` coordinate nulling intact; regenerate `native.parquet` offline from retained captures in `verification-evidence`, update `declarations/se_smhi/station_metadata.json`, rebuild the v4 packaged catalogue, document the 203 `-9999.0` and 1 `0.0` (`90050`) values prominently in `STATION_METADATA_NOTICE`, `catchmentSize` `description`, and `docs/providers/se_smhi.md`, and post factual findings on `#969`.
- Populate `description` and `reference_url` on `StationMetadataField("name", ...)` if documented in retained SMHI docs, and state the listing snapshot date on `active`'s description (matching `uk_ea`/`#1432` snapshot-date convention).
- Keep `elevation_m` unmapped; regenerate `docs/assets/coverage-map.png` against current `main` (shading `SWE` alongside `main`'s countries including `ISR`, `ISL`, `LVA`).
- Retrace Steps 1–7 (verify `fetch.py`, `parse.py`, `declaration.py`, shared test registries added since `454148cd`) and re-run local gates + controlled `verify.py`.

### 3. `de_niwis` (`port/de-niwis`, PR `#1511`, Step 8 `#1444`)

- Merge current `origin/main` (`4c5b49b3`; 208 commits behind, predates Waves 2–4 and `#1541`).
- Remove `urlInstitution`, `urlBetreiber`, and `urlMessstelle` from `STATION_METADATA_FIELDS` in `de_niwis/origins.py` and move them to `withheld_fields` in `verification-evidence` `declarations/de_niwis/station_metadata.json`.
- Keep `bemerkung` after verifying zero personal data across all 58 unique values (note `'0'` on 16 stations in `STATION_METADATA_NOTICE` / docs / `#969` if confirmed as a placeholder).
- Populate concise plain-English `description` and official `reference_url` (`http`/`https`) on every `StationMetadataField` in `de_niwis/origins.py` where official NIWIS docs (`/api/redaktion/215`, `/api/redaktion/203`, etc.) document the field, leaving `None` where undocumented.
- Rebuild the v4 packaged catalogue pinned to the merged `verification-evidence` revision, update `docs/providers/de_niwis.md` (removing agency-link claims and keeping station-metadata caveats concise), refresh generated docs, and verify all shared test registries added since `ffd3f7fa`.
- Retrace Steps 1–7 and re-run local gates + controlled `verify.py`.

### 4. `es_cedex` (`port/es-cedex`, PR `#1540`, Step 8 `#1458`)

- Merge current `origin/main` (`4c5b49b3`; 202 commits behind, resolve shared-registry, generated-doc, and map conflicts).
- Retain and verify the grandfathered host-scoped `tls_ciphers` changes in `src/rivretrieve/_internal/request_policy.py` and `src/rivretrieve/_internal/transport.py` (including full `ty check src` and `tests/test_request_policy.py` / `tests/test_internal_transport.py` cleanliness on current `main`).
- Keep `comentario` and `observ1` in `extra=True` after verifying zero personal data across all unique values (and keep them in `es_cedex.series` annotations).
- Keep the legitimate `docs/reference.md` (`tls_ciphers`) and `docs/usage.md` (bulk-store list) updates; regenerate `docs/assets/coverage-map.png` against current `main` (shading `ESP` alongside `main`'s countries including `ISR`, `ISL`, `LVA`).
- Retrace Steps 1–7 (including bulk-store contracts, `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS` enrollment already present, and shared test registries added since `8542c561`) and re-run local gates + controlled `verify.py`.

## Constraints and observable completion

### Hard constraints

- Preserve source fidelity, failure isolation, and controlled-material security boundaries from `AGENTS.md`, `docs/maintenance/evidence.md`, and `docs/AGENTS.md`. Never leak private archive bodies, local private paths, or credentials into public files, issues, PRs, logs, caches, or distributions.
- Never modify or delete historical `verification-evidence` collections or acceptance records; add versioned native collections cleanly where `native.parquet` must be rebuilt.
- Never weaken mandatory verification checks or modify `tests/typecheck/nominal_window_misuse.py`.
- Keep provider ports out of shared-engine files (`#1576`), except for the explicitly grandfathered host-scoped `tls_ciphers` changes on `port/es-cedex`.

### Observable completion criteria

For **each** of the four ports (`it_sir`, `se_smhi`, `de_niwis`, `es_cedex`) on its updated `port/<provider>` branch:

1. Current `origin/main` is merged cleanly into `port/<provider>` (preserving merge history), with zero remaining merge conflicts against `main` and accurate independent branch counts (`39` providers).
2. All settled alignment changes above are implemented across `RivRetrieve/verification-evidence` (merged first) and `RivRetrieve`, with packaged Format v4 catalogue provenance pinning merged archive revisions.
3. Steps 1–7 of `docs/maintenance/provider-ports.md` have been retraced and any defects uncovered are fixed (or explicitly escalated if a genuine blocker is discovered).
4. All required local verification checks pass on the aligned `port/<provider>` head:
   - `uv run pytest --logic-only`
   - `uv run ruff format --check` and `uv run ruff check`
   - `uv run ty check src`
   - `uv run python scripts/generate_reference.py --check`
   - `uv run python docs/scripts/metadata_fields.py --check`
   - `uv run mkdocs build --strict` (where station-explorer assets are present, plus `tests/test_documentation.py`)
5. Controlled `verify.py` passes against merged `RivRetrieve/verification-evidence` revisions (including `--catalogue-inputs` origin certification, `test_station_metadata_sources.py`, and recorded provider suites), with sanitized acceptance summaries archived in `verification-evidence`.
6. Verified numeric-sentinel findings (`it_sir` `quota == 0.0`, `se_smhi` `catchmentSize == -9999.0`/`0.0`, and `de_niwis.bemerkung == '0'` if applicable) are posted to [#969](https://github.com/RivRetrieve/RivRetrieve/issues/969).
7. Per-port alignment and controlled-verification readiness notes are appended to [#1590](https://github.com/RivRetrieve/RivRetrieve/issues/1590), and `#1589` records completion while leaving all four `port/<provider>` PRs unmerged for `#1590`.

## Risks and genuine uncertainties to check during implementation

- **PII audit on kept free-text columns:** Sampled top values of `de_niwis.bemerkung` (58 unique) and `es_cedex` `comentario`/`observ1` (132 / 184 unique) are purely hydrological/operational, but implementation must inspect all unique strings to confirm zero personal data (e.g., staff names, phone numbers, emails) before certifying them.
- **Unmasked `se_smhi` / `it_sir` tests and assertions:** Existing unit, catalogue, and archive tests on `port/it-sir`, `port/se-smhi`, and `verification-evidence` likely assert the old masked-to-null counts (`61` masked-to-null `quota` rows out of 99 total nulls in `station_metadata.parquet`, `204` masked-to-null `catchmentSize` rows) and `*_raw` columns; update those tests cleanly alongside the verbatim rebuild without weakening non-sentinel assertions.
- **`es_cedex` `transport.py` typing under current `ty check src`:** `_HostTlsHttpAdapter.proxy_manager_for` omits a return type annotation and sets `proxy_kwargs["ssl_context"]` (while `init_poolmanager` sets `pool_kwargs["ssl_context"]`); verify `ty check src` passes cleanly on current `main` (and tighten annotations if needed without changing runtime behavior).
- **Additional Step 1–7 findings during full retrace:** Because `se_smhi`, `de_niwis`, and `es_cedex` predate 200+ commits on `main` (including `#1541` audit remediations and shared test registry additions), the full Steps 1–7 retrace may surface additional test-registry or contract gaps to fix directly on each port branch.

## Open to implementation

- Execution order and parallelization strategy across the four ports (e.g., isolated worktrees under `.worktrees/`).
- Exact wording of `StationMetadataField.description`, `STATION_METADATA_NOTICE`, `withheld_fields` reasons, and provider doc updates.
- Exact `verification-evidence` PR grouping and new collection version identifiers when regenerating `native.parquet`.
- Mechanical merge-conflict resolutions and remediation of routine Step 1–7 contract/test gaps found during the retrace.
