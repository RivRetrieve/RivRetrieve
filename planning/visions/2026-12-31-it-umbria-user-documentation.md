# Italy (Umbria) Regione Umbria Servizio Idrografico (`it_umbria`) — Step 7: User Documentation

- **Program:** `RivRetrieve/RivRetrieve#1602` (tracked in `#870` as `- [ ] 🚧`)
- **Effort issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1674 (**Italy (Umbria) port: 7. User documentation**)
- **Target branch:** `port/it-umbria` (**never `main`**; zero shared-engine edits; no `RivRetrieve/verification-evidence` PR)
- **Prior settled visions on `port/it-umbria`:**
  - Step 1 (`#1668`, closed): `planning/visions/2026-12-30-it-umbria-source-scope-and-access.md`
  - Step 2 (`#1669`, closed): `planning/visions/2026-12-30-it-umbria-station-catalogue-and-metadata.md`
  - Step 3 (`#1670`, closed): `planning/visions/2026-12-30-it-umbria-series-identity-and-physical-meaning.md`
  - Step 4 (`#1671`, closed): `planning/visions/2026-12-30-it-umbria-retrieval-behavior.md`
  - Step 5 (`#1672`, closed): `planning/visions/2026-12-30-it-umbria-provider-integration.md`
  - Step 6 (`#1673`, closed): `planning/visions/2026-12-30-it-umbria-verification.md`
- **Completion designation:** Implementing and verifying this vision on `port/it-umbria` completes https://github.com/RivRetrieve/RivRetrieve/issues/1674. Program `#1602` remains `OPEN` and tracker `#870` retains `- [ ] 🚧` until Step 8 final review and merge to `main`.

---

## 1. Objective and Why It Matters

Steps 1–6 delivered, integrated, and independently verified the `it_umbria` `BulkStore` provider on `port/it-umbria` (`320f6268`) and `RivRetrieve/verification-evidence` (`main` `fa49cf4`). However, `docs/providers/it_umbria.md` is still a 64-line Step 5 baseline stub (containing an em dash, internal tokens such as `discharge_daily_avgday`, `SOURCE_SILENT`, and `PUBLISHED_NULL`, no `"What you can retrieve"` table, and no verified example output), and `README.md`, `docs/README.md`, and `docs/usage.md` do not yet list `it_umbria` (leaving `tests/test_coverage_map.py::test_catalogue_counts_match_readme_and_observation_capabilities` deferred since Step 5).

Step 7 expands `docs/providers/it_umbria.md` into a complete, user-facing bulk-provider guide matching `docs/AGENTS.md` and `docs/providers/es_cedex.md`, enrolls `it_umbria` in `README.md`, `docs/README.md`, and `docs/usage.md`, and adds an automated documentation test (`tests/test_it_umbria_documentation.py`) verifying prose rules, catalogue parity, cross-links, offline examples, and character-for-character output parity against retained Step 1 `storico` ZIPs — strictly on `port/it-umbria` with zero shared-engine edits and no `RivRetrieve/verification-evidence` PR.

---

## 2. Settled Design Decisions

### 2.1 Complete Provider Guide (`docs/providers/it_umbria.md`)

Follow `docs/AGENTS.md` and `docs/maintenance/provider-ports.md` (Step 7) strictly, reusing the bulk-provider page layout of `docs/providers/es_cedex.md`:

- **Prose and hygiene rules:**
  - Plain, factual hydrological English aimed at an educated reader in hydrology with basic Python knowledge.
  - Zero em dashes (`\u2014`) and zero ` -- `; zero rhetorical contrastive negation; zero internal code/contract tokens (`product_id`, `result.outcomes`, `discharge_daily_avgday`, `discharge_daily_min`, `discharge_daily_max`, `stage_daily_avgday`, `stage_daily_min`, `stage_daily_max`, `SOURCE_SILENT`, `PUBLISHED_NULL`, `ValueState`, `AnnotationScope`, `minimum_interval_seconds`, `max_in_flight`) in user prose.
  - Do not present one worked example as proof of continuous coverage across other stations or dates.
- **Opening summary table:**
  - Standardized table layout without em dashes (`Regione Umbria, Servizio Idrografico`), including `Provider` (`it_umbria`), `Country` (`Italy (Umbria)` or `Italy`), `Published by`, `Quantities`, `Stations in the catalogue` (`52`: `43` discharge and stage, `9` stage only; availability depends on period), `Station metadata` (linking `../station-metadata.md#fields-by-provider`), `Credentials` (`None`), `Request policy` (no published numeric rate limit, directing readers to `rr.policy("it_umbria")` and linking `[Policies by provider](../request-policies.md#policies-by-provider)`), `Access` (explicit regional CKAN archive download, then local retrieval), `Terms` (`CC-BY 4.0`, attribution required, linking `#terms-and-citation`), and `Agency documentation`.
- **Leading verified practical example (`354500`, *Cannara*, `2024-01-01` to `2024-01-07`):**
  - Open with `rr.download("it_umbria")` to prepare the local compiled bulk store.
  - Follow with a concise retrieval block for station `354500` (*Cannara*, zero EStreams `IT_UMB` discrepancy across `10,589 / 10,589` days in Step 6) over `2024-01-01` to `2024-01-07` via `rr.find(provider="it_umbria", station="354500")` and `rr.fetch(selection, start="2024-01-01", end="2024-01-07", cache="bypass")`, printing a clean preview showing both `m3/s` discharge and `m` stage rows with `time_zone="unknown"`, total row count, and `result.issues` (`()`).
  - Verify the exact `text` output block against **both** a live download from `dati.regione.umbria.it` and the retained Step 1 `storico` ZIPs.
  - Include a companion `rr.cache_status("it_umbria")` example (`present` / `None`, explaining why `source_vintage` is `None`, why `cache="bypass"` and `cache="reuse"` both read the compiled local store, and why `cache="refresh"` is refused in favor of explicit `rr.download("it_umbria")`), plus a short offline discovery snippet (`rr.series`, `rr.metadata(..., extra=True)`, `rr.policy("it_umbria")`).
- **Canonical `"What you can retrieve"` table:**
  - Use the exact required header:
    `| Quantity filter | Source field / \`variant\` | Frequency | Statistic | Source unit | Returned unit |`
  - Document all 6 daily series using Regione Umbria's source identifiers (`published_id` values, with `variant` unset / `null`):
    - `discharge` | `` `portata_storico:AVGDAY` `` | Daily | Unknown | `mc/s` | `m3/s`
    - `discharge` | `` `portata_storico:MINDAY` `` | Daily | Min | `mc/s` | `m3/s`
    - `discharge` | `` `portata_storico:MAXDAY` `` | Daily | Max | `mc/s` | `m3/s`
    - `stage` | `` `livello_storico:AVGDAY` `` | Daily | Unknown | `m` | `m`
    - `stage` | `` `livello_storico:MINDAY` `` | Daily | Min | `m` | `m`
    - `stage` | `` `livello_storico:MAXDAY` `` | Daily | Max | `m` | `m`
  - Explain unit conversion (`mc/s` → `m3/s`, factor `1.0`; stage in `m`) and practical selection: `rr.find(provider="it_umbria", statistic="mean")` returns empty because `AVGDAY` has unknown statistic; users wanting `AVGDAY` omit `statistic` (or inspect `published_id` in `rr.series(selection)` and isolate with `rr.pick(..., series_id=...)`), while `statistic="min"` and `statistic="max"` select daily extrema directly.
- **Required user-facing sections and verified caveats:**
  1. **Who measures, and who publishes:** Regione Umbria *Servizio Idrografico* (`dati.regione.umbria.it` CKAN open-data portal and `servizioidrografico.regione.umbria.it`). Network scope: `52` flowing-water river stations (`43` discharge and stage, `9` stage only). Explicit exclusions: `5` non-river Lake Trasimeno, canal, and flood-basin gauges (`74200`, `75000`, `485300`, `151800`, `407200`), `5` registry-only hydrometric stations with no historical archive rows (`27000`, `77400`, `152000`, `152200`, `407300`), and the separate `anno_corrente` rolling feed.
  2. **Downloading the archive & historical scope:** Dynamic CKAN `package_show` discovery of both weekly-Monday `storico` ZIPs (`~3.5 MB` discharge + `~4.1 MB` stage compressed, compiling `3,157,362` daily rows across `285` series in the `2026-12-30` snapshot; `500 MB` free-space pre-check; `RIVRETRIEVE_CACHE_DIR` configuration; atomic replacement on success and rollback preservation on failure). Verified historical span: `1990-10-12` to `2026-10-01` (discharge) and `1985-01-01` to `2026-12-01` (stage) in the `2026-12-30` snapshot. Document two practical historical caveats clearly:
     - **Early-January rollover lag:** Because `it_umbria` compiles the historical `storico` ZIPs (refreshed weekly on Mondays) rather than merging `anno_corrente`, there can be a brief early-January gap while Regione Umbria folds the just-finished year into `storico`.
     - **Pre-1990 *Annali Idrologici* records:** Earlier historical daily discharge back to `1925–1929` on some gauges (for example `45300`, `354200`, `77200`) is published separately in Regione Umbria's *Annali Idrologici* (`annali.regione.umbria.it`) without an explicit open-data redistribution licence and falls outside this CC-BY 4.0 `dati.regione.umbria.it` port.
  3. **What you can retrieve & `AVGDAY` midrange caveat:** Explain plainly that published `AVGDAY` equals `(MINDAY + MAXDAY) / 2` (daily midrange) on `99.93%` of non-flat discharge days and `97.01%` of non-flat stage days rather than a true 24-hour arithmetic mean, so RivRetrieve leaves its statistic unknown and excludes it from `statistic="mean"` queries. Also summarize station metadata succinctly (directing readers to `rr.metadata_fields("it_umbria")` and `../station-metadata.md#fields-by-provider`): `station_name` is populated in core, `water_body_name`, `elevation_m`, `elevation_datum`, and `drainage_area_km2` are unavailable (`null`), and `COMUNE`, `PROVINCIA`, and `LOCALITA` appear in `extra=True` (noting `913200` is absent from `Elenco Stazioni` so `PROVINCIA` and `LOCALITA` are `null`, and `913300` leaves `LOCALITA` `null`).
  4. **Time, vertical reference, missing values, raw extremes, and annotations:** Naive calendar dates at `00:00:00` with `time_zone="unknown"` (`rr.to_utc` refuses rather than inventing a time zone); no published day boundary or stage vertical reference/datum; literal `"NA"` rows preserved as `null` while absent dates emit no row; finite raw extremes (including negative discharge down to `-0.395 m3/s` and negative/spike stage readings `-291.8 m` to `+2621.44 m` in the verified snapshot) preserved verbatim without filtering; no observation- or series-level annotation columns (`rr.annotations(result)` is empty; optional `receipts=True` returns Parquet store excerpts).
  5. **Terms, citation, and sources:** English explanation of **CC-BY 4.0** (`https://dati.regione.umbria.it/notelegali/`), verbatim Italian attribution quote from `notelegali`, a clearly labelled **Suggested citation** distinct from Regione Umbria's wording, and dated official source links (`2026-12-30`) noting that a single worked example does not guarantee continuous coverage, plus a link to the private `RivRetrieve/verification-evidence` repository.

### 2.2 Top-Level Navigation, Usage, and `README.md` Coverage Enrollment

- `README.md`:
  - Update the provider count sentence from `forty-three different providers in thirty-three countries.` to `forty-four different providers in thirty-three countries.`
  - Add `| Italy | Regione Umbria, Servizio Idrografico | \`it_umbria\` | 52 | Bulk download |` in alphabetical order directly after `it_sir`.
  - Append a concise footnote directly after the `it_sir` footnote: `See the [Umbria provider guide](https://rivretrieve.github.io/providers/it_umbria/) for daily midrange semantics, archive scope, and limitations.`
  - `docs/assets/coverage-map.png` requires **no** edit because Italy is already shaded green by existing Italian providers.
- `docs/README.md`:
  - Add `- [Italy (Umbria): Regione Umbria Servizio Idrografico](providers/it_umbria.md)` in alphabetical order directly after `Italy (Tuscany): Regione Toscana SIR`.
- `docs/usage.md`:
  - Update line 494 from `Canada (\`ca_eccc\`), Chile (\`cl_dga\`), Poland (\`pl_imgw\`) and Spain (\`es_cedex\`) read compiled stores from bulk downloads.` to `Canada (\`ca_eccc\`), Chile (\`cl_dga\`), Italy (Umbria, \`it_umbria\`), Poland (\`pl_imgw\`) and Spain (\`es_cedex\`) read compiled stores from bulk downloads.`
- `mkdocs.yml`, `docs/station-metadata.md`, `docs/request-policies.md`, and `docs/_generated/reference-tables.md` already include `it_umbria` from Step 5 and should remain clean (`metadata_fields.py --check` and `generate_reference.py --check` green).

### 2.3 Automated Documentation Test (`tests/test_it_umbria_documentation.py`)

Add `tests/test_it_umbria_documentation.py` (mirroring `tests/test_es_cedex_documentation.py`):
- `test_it_umbria_page_catalogue_links_and_offline_examples`:
  - Blocks `socket.socket.connect` / `connect_ex`.
  - Verifies zero em dashes (`\u2014`) or ` -- ` and zero forbidden internal tokens (`product_id`, `result.outcomes`, `discharge_daily_avgday`, `stage_daily_avgday`, `SOURCE_SILENT`, `PUBLISHED_NULL`, `ValueState`, `AnnotationScope`, `minimum_interval_seconds`, `max_in_flight`).
  - Parses and compiles every Python code block in `docs/providers/it_umbria.md`, checks the canonical `"What you can retrieve"` table header and all 6 rows against the packaged `it_umbria` catalogue (`52` stations, `43` discharge / `52` stage, `285` series, units, `frequency="P1D"`, `statistic` values, `variant is None`, `time_zone is None`).
  - Checks cross-links across `README.md`, `docs/README.md`, `mkdocs.yml`, `docs/usage.md`, and `docs/station-metadata.md`.
  - Executes the offline selection/discovery snippets and replays every documented Python+`text` output block offline against a compiled local store populated with verified `354500` rows, asserting exact character-for-character `stdout` match, `rr.to_utc` refusal, empty `rr.annotations(result)`, and CC-BY 4.0 provenance.
- `test_it_umbria_page_examples_replay_retained_archives`:
  - Decorated with `@pytest.mark.governing("maintenance/catalogue/it_umbria/official", "maintenance/catalogue/it_umbria/official/selection.json")`.
  - Verifies SHA-256 of both retained Step 1 `storico` ZIPs against `selection.json`, extracts a minimal station-filtered slice containing all genuine `354500` (*Cannara*) rows from both retained ZIPs into clean local ZIPs, compiles via `compile_it_umbria`, and runs every documented Python+`text` output block asserting exact character-for-character `stdout` equality against `docs/providers/it_umbria.md`.

---

## 3. Repository Facts & Constraints

- **Target branch:** `port/it-umbria` only (**never `main`**).
- **Zero shared-engine edits, zero runtime/catalogue code edits, and no `RivRetrieve/verification-evidence` PR:** Step 7 modifies only `docs/providers/it_umbria.md`, `README.md`, `docs/README.md`, `docs/usage.md`, and `tests/test_it_umbria_documentation.py`.
- **No private data leakage:** Keep private local paths, usernames, raw archive internals, and verification logs out of public docs and PRs.

---

## 4. Observable Evidence of Success

1. `docs/providers/it_umbria.md` is expanded into the complete live-verified bulk-provider guide, `README.md`, `docs/README.md`, and `docs/usage.md` are updated, and `tests/test_it_umbria_documentation.py` is added.
2. Live check against `dati.regione.umbria.it` confirms the `354500` (*Cannara*, `2024-01-01`..`2024-01-07`) practical example and `rr.cache_status("it_umbria")` block produce the exact documented `text` outputs.
3. Local validation passes cleanly on both the candidate PR branch and post-merge on `port/it-umbria`:
   - `ruff format --check tests/test_it_umbria_documentation.py`, `ruff check tests/test_it_umbria_documentation.py`.
   - `docs/scripts/metadata_fields.py --check` and `scripts/generate_reference.py --check`.
   - `pytest -q --logic-only tests/test_it_umbria_documentation.py tests/test_documentation.py tests/test_reference_contracts.py tests/test_coverage_map.py`.
4. Controlled `verify.py --catalogue-inputs` passes (`status: "passed"`) against merged `RivRetrieve/verification-evidence` `main` (`fa49cf4` or newer) executing `tests/test_it_umbria_documentation.py tests/test_catalogue_origin_certification.py -k it_umbria` (including `test_it_umbria_page_examples_replay_retained_archives` and the private source/metadata governing tests), both on the PR branch and post-merge on `port/it-umbria`.
5. Independent review passes (`APPROVE`), PR merges into **`port/it-umbria`** (never `main`) with passing CI and `closingIssuesReferences == []`, disposable checkouts are removed, and `#1674` is commented and closed (`COMPLETED`) while `#1602` remains `OPEN` and `#870` retains `- [ ] 🚧`.

---

## 5. Explicit Exclusions (Deferred to Step 8)

- **Step 8 (`#1675` — *Final review*):** Manual-review stop gate, alignment of `port/it-umbria` with latest `main`, final PR from `port/it-umbria` to `main`, and updating `#870`.

---

## 6. Open to Implementation

- Exact CSV preview formatting/grouping columns in the `354500` worked example (provided it shows both `m3/s` discharge and `m` stage cleanly with `time_zone="unknown"` and `result.issues == ()`) and exact section subheadings within the shared `docs/providers/es_cedex.md` layout.
