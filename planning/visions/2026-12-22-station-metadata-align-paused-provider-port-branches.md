# Station metadata alignment for paused provider-port branches

- **Associated issue:** [RivRetrieve/RivRetrieve#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432)
- **Program:** [RivRetrieve/RivRetrieve#1423](https://github.com/RivRetrieve/RivRetrieve/issues/1423) (follows merged Efforts [#1424](https://github.com/RivRetrieve/RivRetrieve/issues/1424), [#1425](https://github.com/RivRetrieve/RivRetrieve/issues/1425), [#1426](https://github.com/RivRetrieve/RivRetrieve/issues/1426), [#1427](https://github.com/RivRetrieve/RivRetrieve/issues/1427), and audit Waves 1-4 [#1428](https://github.com/RivRetrieve/RivRetrieve/issues/1428)-[#1431](https://github.com/RivRetrieve/RivRetrieve/issues/1431))
- **Follow-up review and merge Effort:** [RivRetrieve/RivRetrieve#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541)
- **Verified baselines:**
  - `RivRetrieve` `origin/main` at `8542c561a968dccfb836e960fa04ed86ed1ed702` (v4 station metadata contract, all 31 built-in providers audited through Wave 4)
  - `verification-evidence` `origin/main` at `7e29565f4614e58df32cb7b31969424a57c5d073` (uniform per-provider `declarations/<provider>/station_metadata.json` contract and source tests)
- **Completion statement:** Completing and verifying alignment for all six in-scope ports below across `verification-evidence` and `RivRetrieve`, posting any verified numeric-placeholder evidence to [#969](https://github.com/RivRetrieve/RivRetrieve/issues/969), recording alignment readiness on [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541), and noting `ie_epa`'s deferred v3 state completes [#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432). Publishing this vision leaves `#1432` open.

## Problem and desired outcome

All 31 built-in providers on `main` now ship v4 station metadata (fixed shared core columns, curated verbatim provider-specific extra columns, `metadata_fields.json`, and uniform per-provider review declarations in `verification-evidence`). Six paused provider ports that were at Step 8 before or right around the redesign cannot cleanly merge into `main`: five still ship format-3 catalogues and import `MetadataField` or v3 helpers removed by `17f35224`, and the sixth (`is_imo`) is on v4 but lacks the Wave 2-4 extra-field audit and has a generated-docs conflict with `main`.

**Desired outcome:** Bring all six in-scope `port/<provider>` branches up to date with `main`, migrate and thoroughly audit each port's station metadata to the same v4 standard as `main`'s 31 built-in providers (and `uk_ea`), align their `verification-evidence` declarations, native collections, and tests, and rerun controlled verification so every port is ready for final Step 8 review and merge in [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541).

Do **not** merge any `port/<provider>` branch into `main` as part of this vision. Final review and merge onto `main` belong to [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) and each port's Step 8 issue.

## Scope and per-provider visions (progressive discovery)

Read the shared rules in this document first, then follow the linked per-provider vision for each port's starting state, merge conflicts, native source fields, archive files, and port-specific uncertainties.

| Port | Branch / Public PR | Step 8 issue | Current state | Per-provider vision |
|---|---|---|---|---|
| `ar_snih` | `port/ar-snih` / [#1371](https://github.com/RivRetrieve/RivRetrieve/pull/1371) (draft) | [#1351](https://github.com/RivRetrieve/RivRetrieve/issues/1351) | v3, 19 behind `main`, unmerged archive PR `verification-evidence#232` | [ar_snih alignment](2026-12-22-ar-snih-station-metadata-alignment.md) |
| `de_bayern` | `port/de-bayern` / [#1317](https://github.com/RivRetrieve/RivRetrieve/pull/1317) | [#1226](https://github.com/RivRetrieve/RivRetrieve/issues/1226) | v3, 26 behind `main`, English native names, embedded archive review | [de_bayern alignment](2026-12-22-de-bayern-station-metadata-alignment.md) |
| `de_rlp` | `port/de-rlp` / [#1418](https://github.com/RivRetrieve/RivRetrieve/pull/1418) | [#1359](https://github.com/RivRetrieve/RivRetrieve/issues/1359) | v3, 23 behind `main`, 7-field source, embedded archive review | [de_rlp alignment](2026-12-22-de-rlp-station-metadata-alignment.md) |
| `il_iwa` | `port/il-iwa` / [#1412](https://github.com/RivRetrieve/RivRetrieve/pull/1412) | [#1316](https://github.com/RivRetrieve/RivRetrieve/issues/1316) | v3, 26 behind `main`, embedded archive review | [il_iwa alignment](2026-12-22-il-iwa-station-metadata-alignment.md) |
| `is_imo` | `port/is-imo` / [#1497](https://github.com/RivRetrieve/RivRetrieve/pull/1497) | [#1395](https://github.com/RivRetrieve/RivRetrieve/issues/1395) | v4, 6 behind `main`, needs Wave 2-4 extra-field audit | [is_imo alignment](2026-12-22-is-imo-station-metadata-alignment.md) |
| `lv_lvgmc` | `port/lv-lvgmc` / [#1370](https://github.com/RivRetrieve/RivRetrieve/pull/1370) | [#1327](https://github.com/RivRetrieve/RivRetrieve/issues/1327) | v3, 18 behind `main`, unmerged archive PR `verification-evidence#231` against deleted `review.json` | [lv_lvgmc alignment](2026-12-22-lv-lvgmc-station-metadata-alignment.md) |

### Explicit exclusions

- **`uk_ea` (`port/uk-ea`):** Already aligned to v4 in [#1504](https://github.com/RivRetrieve/RivRetrieve/pull/1504) and `RivRetrieve/verification-evidence#276`. Awaits [#588](https://github.com/RivRetrieve/RivRetrieve/issues/588) and Step 8 approval in [#598](https://github.com/RivRetrieve/RivRetrieve/issues/598). Do not redo it.
- **`ie_epa` (`port/ie-epa`, [#875](https://github.com/RivRetrieve/RivRetrieve/issues/875) / Step 8 [#1112](https://github.com/RivRetrieve/RivRetrieve/issues/1112)):** Intentionally deferred out of `#1432` because live review is blocked by Ireland EPA's Azure WAF JS challenge. **Note:** `port/ie-epa` remains on the old v3 station metadata design and must remain listed in `verification-evidence`'s `IN_FLIGHT_PORTS` test exception until EPA access returns and it is aligned. Do not bypass the WAF challenge or delete `ie_epa`'s embedded `station_metadata_review` from `declarations/ie_epa/catalogue.json`.
- **Other active ports (`de_niwis`, `es_cedex`, `it_sir`, `se_smhi`):** Outside `#1432`; they align with `main` before Step 8 under the standard rules in `docs/maintenance/provider-ports.md`.
- **Merging any `port/<provider>` branch into `main`:** Deferred to [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541).
- **Package-wide numeric placeholder stripping:** Deferred to [#969](https://github.com/RivRetrieve/RivRetrieve/issues/969).

## Settled decisions and cross-port metadata policy

Follow `docs/maintenance/provider-ports.md` ("2. Station catalogue and metadata"), `docs/maintenance/evidence.md`, `docs/AGENTS.md`, and `verification-evidence/docs/station-metadata-review.md`. Use Simon's `uk_ea` alignment on `port/uk-ea` (`planning/visions/2026-12-21-uk-ea-station-metadata-alignment.md`) as a concrete reference for branch hygiene and notice conventions.

1. **Thorough audit bar:** Bring every in-scope port to the same v4 + audited extra-fields standard as `main`'s 31 built-in providers. Expose curated station and basin discovery facts under exact verbatim native field names (`StationMetadataField`, original spelling and language, no invented unit suffixes). Account for all non-exposed raw station fields in `withheld_fields` with concrete reasons in `declarations/<provider>/station_metadata.json`.
2. **Documentation on every field:** Author a concise plain-English `description` (never placeholder text) and an official `http`/`https` `reference_url` whenever the agency documents a field. Leave `description=None` when the agency publishes no documentation rather than guessing from the field name.
3. **Rebuild from retained archive evidence:** Reuse retained original captures in `verification-evidence` without taking new live captures. Regenerate `native.parquet` where earlier builds renamed columns to English or dropped native fields. Published stations, coordinates, products, station-products, and series must remain unchanged unless a real bug is uncovered and documented.
4. **Core-column semantics:** Populate `core_column` (`station_name`, `water_body_name`, `drainage_area_km2`, `elevation_m`, plus `elevation_datum` via `datum=` or `datum_field=` with `datum_support=`) only when source meaning and convertible unit match the shared contract. Fields whose meaning differs (for example, a basin name rather than a watercourse name) stay `core_column=None` as extra columns.
5. **Time-varying status and condition fields:** Follow the `uk_ea` precedent. Publish verified status/condition fields under their native names, state the listing snapshot date in each field's `description` and in `STATION_METADATA_NOTICE`, and keep them informational only (never filter stations or affect fetching).
6. **Numeric placeholders, string placeholders, and outliers (deferred to [#969](https://github.com/RivRetrieve/RivRetrieve/issues/969)):** Match `main`'s current v4 contract (`si_arso` and `ba_fhmzbih` precedents). Preserve agency-published numeric values verbatim in core and native columns without inventing range filters or ad-hoc stripping. For string-encoded numeric quantities parsed with `QuantityParseRule`, unparseable strings, blanks, and placeholders leave the core numeric column null while remaining verbatim in `extra=True`. For plain string columns (`station_name`, `water_body_name`, and string extras), preserve source strings verbatim per `main`'s source-fidelity rules rather than introducing divergent ad-hoc stripping across ports. Document known placeholders and outliers in `STATION_METADATA_NOTICE` and in the archive declaration's `limitations`. Whenever implementation uncovers or verifies agency-documented numeric placeholders (or checks existing builder stripping such as `ar_snih`'s non-positive handling), post a concise factual evidence comment on [#969](https://github.com/RivRetrieve/RivRetrieve/issues/969) to inform future grilling.
7. **Unexplained codes:** Withhold coded fields with reasons unless the agency publishes a lookup table; if a lookup table exists in verified evidence, expose both the code and its label.
8. **Known-corrupted fields:** Withhold fields that verified evidence shows are corrupted (for example, `is_imo`'s `catchment_size` or `lv_lvgmc`'s `ELEVATION`), citing the evidence in `withheld_fields`.
9. **Sound quantities with unknown units:** Expose as extra columns with `core_column=None` (`br_ana` precedent) without inventing units or datums.
10. **Personal data and free-text remarks:** Always withhold personal data (such as staff names) and uncurated free-text notes.
11. **Shared-engine limits:** If `StationMetadataField` or `QuantityParseRule` cannot faithfully represent a required source field, follow `main` precedent or open a dedicated shared-engine issue rather than hiding special-case rules in provider code.

## Delivery, branch, and archive rules

- **Target branches:** Deliver each port's public changes through a reviewed PR targeting its existing `port/<provider>` branch (never `main`), starting by merging current `main` into the port branch in the same PR as the v4 conversion so the port stays working at every merged commit on the port branch.
- **Preserve merge history:** Do not squash PRs whose catalogue provenance references their own commits.
- **Archive first and declaration wiring:** Land each port's `verification-evidence` changes (v4 `declarations/<provider>/station_metadata.json`, removal of embedded `station_metadata_review` or legacy `review.json` entries, regenerated native collections where required, updated source verifiers/tests, and `BUILTIN_PROVIDERS` / `EXTRACTED_CATALOGUE_PROVIDERS` / `IN_FLIGHT_PORTS` updates) through reviewed archive PRs first, so published public catalogue provenance pins merged archive revisions. On the public branch, wire `("maintenance/catalogue/<provider>/station_metadata.json", None)` in each provider's `CATALOGUE_BUILD_DECLARATIONS` and align `tests/_provenance.py` / `tests/test_catalogue_origin_certification.py` staging so `provenance.json` pins `declarations/<provider>/station_metadata.json`. For ports with existing open archive PRs (`ar_snih` `verification-evidence#232`, `lv_lvgmc` `verification-evidence#231`, `de_rlp` `verification-evidence#253`), update or replace them cleanly without discarding historical archive evidence.
- **Keep retrieval intact:** Acquisition, parsing, series identity, and Steps 3-5 contracts must remain unchanged unless the merge with `main` requires mechanical adaptation.
- **Provider counts and generated docs:** Because each `port/<provider>` branch is independent of the other five until merged into `main`, each branch's docs and tests should reflect `main`'s 31 built-in providers plus that one port (32 total; update country/live counts accurately for that port), and regenerate `docs/station-metadata.md`, `docs/_generated/reference-tables.md`, and `docs/request-policies.md` cleanly.
- **Security and archive immutability:** Keep controlled source material, private paths, credentials, and raw archive bodies out of `RivRetrieve`, public issues, PRs, logs, caches, and distributions. Never modify or delete historical `verification-evidence` collections or acceptance records.
- **Handoff to [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541):** As each port finishes alignment and controlled verification, post a concise readiness note on [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541) (and on the port's Step 8 issue if helpful) recording the aligned branch SHA, merged archive SHA, exposed extra fields, and any caveats for final review.

## Observable completion

For **each** of the six in-scope ports on its updated `port/<provider>` branch:
- Current `main` is merged cleanly into `port/<provider>`, and the port uses v4 station metadata (`catalogue_format_version: 4`, wide `station_metadata.parquet`, `metadata_fields.json`, `StationMetadataField` declarations, no removed v3 imports).
- `rr.metadata` returns the shared core columns, `rr.metadata(..., extra=True)` returns the curated native-named extra columns, and `rr.metadata_fields(<provider>)` carries verified descriptions and reference URLs (or `None` where undocumented).
- Stations, coordinates, products, station-products, and series match the pre-alignment catalogue (any unintended change is investigated and resolved).
- `verification-evidence` holds the merged v4 `declarations/<provider>/station_metadata.json` with bindings and passing v4 source tests, and no embedded `station_metadata_review` remains in `catalogue.json` for the six ports (`ie_epa` remains undisturbed in `IN_FLIGHT_PORTS`).
- All required checks pass on the merged `port/<provider>` branch against merged archive revisions:
  - `uv run pytest --logic-only`
  - `uv run ruff format --check` and `uv run ruff check`
  - `uv run ty check src` (do not touch `tests/typecheck/nominal_window_misuse.py`)
  - `uv run python docs/scripts/metadata_fields.py --check`
  - `uv run python scripts/generate_reference.py --check` and documentation tests
  - controlled verification (`verify.py`) and updated acceptance summaries for the aligned revision
  - report unavailable mandatory evidence as blocked; never weaken checks.
- Public docs (`docs/station-metadata.md`, `docs/providers/<provider>.md`, `docs/catalogue-provenance.md`, `README.md`) follow `docs/AGENTS.md` and accurately describe the v4 metadata and provider counts.
- Any verified numeric placeholders encountered are documented in comments on [#969](https://github.com/RivRetrieve/RivRetrieve/issues/969).
- Alignment completion and verification pointers are recorded on [#1541](https://github.com/RivRetrieve/RivRetrieve/issues/1541), and [#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432) records completion of the six ports while noting that `ie_epa` remains deferred on the old v3 metadata design.

## Open to implementation

- Order and parallelisation of the six port alignments.
- Exact per-field `expose` vs `withhold` choices inside the settled rules above after inspecting retained archive release assets (where raw payloads are not in git).
- Exact Polars dtypes, description wording, official reference URLs, module layout, and merge-conflict resolutions on each port branch.
