# Germany (Rhineland-Palatinate) LfU RLP Wasserportal (`de_rlp`): Step 7: User documentation

- **Effort issue:** [RivRetrieve/RivRetrieve#1358](https://github.com/RivRetrieve/RivRetrieve/issues/1358) (implementing and verifying this vision completes `#1358`).
- **Parent Program:** [RivRetrieve/RivRetrieve#1302](https://github.com/RivRetrieve/RivRetrieve/issues/1302) (do **not** close `#1302` or modify its assignee).
- **Target branch:** **`port/de-rlp`** (**never `main`**) for `RivRetrieve/RivRetrieve`. No changes to `RivRetrieve/verification-evidence` are required.
- **Workflow references:** [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#7-user-documentation), [`docs/AGENTS.md`](../../docs/AGENTS.md), and [`docs/providers/de_pegelonline.md`](../../docs/providers/de_pegelonline.md) / [`docs/providers/ie_opw.md`](../../docs/providers/ie_opw.md) (Step 7 of 8; Step 8 `#1359` remains the manual-review stop gate).

---

## 1. Desired Outcome and Why It Matters

Replace the Step 2 catalogue-only placeholder in `docs/providers/de_rlp.md` with complete, accurate user documentation explaining the verified delivered behavior of `de_rlp` on `port/de-rlp` (`9e046424`), wire navigation and metadata data-rights links across the documentation site, and add automated documentation contract and recorded-example tests (`tests/test_de_rlp_documentation.py`).

Users reading `docs/providers/de_rlp.md` should be able to discover gauges, retrieve discharge and stage observations, understand rolling-retention limits, unknown time-zone consequences, vertical-datum and raw-data caveats, and follow LfU RLP's `CC BY 4.0` attribution requirements without reading maintainer research records or source code.

---

## 2. Established Baseline from Steps 1 to 6

Steps 1 to 6 are merged and post-merge verified on `port/de-rlp` (`9e046424`) and `RivRetrieve/verification-evidence` (`main`, `6e03fae`):

- **Prior visions:**
  - Step 1 (`#1352`): [`2026-12-18-de-rlp-source-scope-and-access.md`](./2026-12-18-de-rlp-source-scope-and-access.md)
  - Step 2 (`#1353`): [`2026-12-18-de-rlp-station-catalogue-and-metadata.md`](./2026-12-18-de-rlp-station-catalogue-and-metadata.md)
  - Step 3 (`#1354`): [`2026-12-18-de-rlp-series-identity-and-physical-meaning.md`](./2026-12-18-de-rlp-series-identity-and-physical-meaning.md)
  - Step 4 (`#1355`): [`2026-12-19-de-rlp-retrieval-behavior.md`](./2026-12-19-de-rlp-retrieval-behavior.md)
  - Step 5 (`#1356`): [`2026-12-19-de-rlp-provider-integration.md`](./2026-12-19-de-rlp-provider-integration.md)
  - Step 6 (`#1357`): [`2026-12-19-de-rlp-verification.md`](./2026-12-19-de-rlp-verification.md)
- **Already current on `port/de-rlp` (`9e046424`):**
  - `README.md` (provider table row for `de_rlp`, `138` stations, `Germany`, `Open`).
  - `docs/request-policies.md` (generated `de_rlp.restdienste` policy row).
  - `docs/_generated/reference-tables.md` (`de_rlp` live provider summary and product unit rows).
  - `docs/station-metadata.md` (`Fields by provider` table row for `de_rlp`: `messstelle`, `gewaesser`, `pnp_value_m (m)`).
  - `docs/scripts/coverage_map.py` (`"de_rlp": "DEU"`).
  - Retained captures already bound at `maintenance/observations/de_rlp/retrieval` (including `retrieval_web/de-rlp-ret-ptm-q-2718040300`, covering `2024-12-20` to `2026-12-18` at station `2718040300` Altenahr).
- **Verified delivered behavior to document accurately:**
  - **Catalogue & network:** `138` state river gauges (*Landespegel*) from `/P/info/messstellen` (`129` active with witnessed non-null observations across the 4 rolling products; `9` with `unknown` availability across all 4 products), reprojected from `EPSG:25832` to `EPSG:4326`, zero overlap with federal WSV `de_pegelonline`. Excluded from v1: `23` GeoServer WFS-only gauges and `8` uncatalogued `P15`-only IDs, the email-only historical `AKSAM` download wizard (`aksam-web.rlp-umwelt.de/aksam`), and the summer-only `tageswerte` chart widget.
  - **Four admitted REST v01 routes (no `variant` parameter, no observation annotations):**
    - `PTM/Q`: daily (`P1D`) mean (`mean`) discharge, `m³/s` returned as `m3/s` (rolling ~2 years / ~729 days).
    - `PTM/W`: daily (`P1D`) mean (`mean`) stage above gauge zero, `cm` converted to `m` (÷ 100) (rolling ~2 years / ~729 days).
    - `P15/Q`: 15-minute (`PT15M`) discharge, `Statistic` = `Unknown`, `m³/s` returned as `m3/s` (rolling ~91 days).
    - `P15/W`: 15-minute (`PT15M`) stage above gauge zero, `Statistic` = `Unknown`, `cm` converted to `m` (÷ 100) (rolling ~91 days).
  - **Gauge-zero elevation & stage datums:** `rr.metadata(...)` exposes `messstelle`, `gewaesser`, and `pnp_value_m` (`m`, gauge zero / *Pegelnullpunkt*, not ground altitude; `136` populated, `2` `source_null` at `2544070800` and `2679060200`). Per-station stage `vertical_datum`: `128` `DHHN2016`, `4` `DHHN92` (all 4 zero-product gauges: `2392060000`, `2393030800`, `2540080400`, `2546060200`), and `6` unstated (`4` `(-)` + `2` null `pnp`). Station `2698070000` (*Burgen 2*, *Baybach*) publishes `88977(DHHN2016)` (an apparent missing decimal separator for `88.977 m`), preserved verbatim as `88977.0`.
  - **Raw operational data, nulls, and negative values:** All REST v01 values are unchecked raw operational readings (*ungeprüfte Rohdaten*) subject to retrospective revision and occasional sensor glitches. Missing timestamps are absent rows; `P15` feeds also emit explicit `null` slots that RivRetrieve preserves separately from absent rows and `0.0`. Negative stage values below gauge zero (such as `-1.89 m` at `2541057900` *Idar*) and occasional raw negative `P15/Q` sensor artifacts (such as `-8.999 m³/s` observed at `2698040400` *Thörlingen* in Step 6) are returned verbatim without silent filtering.
  - **Time zone, rolling bounds, `HTTP 404`, and upstream draft status:** LfU RLP's REST documentation leaves `[Zeitbezug]` unfilled and does not declare a time zone, so `time_zone` stays `"unknown"` and `rr.to_utc(result)` refuses conversion (`FatalContractError`). Queries extending before rolling retention or past the latest published timestamp produce unresolved gaps in `rr.series(result)` without caching them as complete empty data, while covered windows accumulate cleanly with `cache="reuse"`. Valid stations with no data in the rolling window return `HTTP 404` (`Keine Daten gefunden`), which RivRetrieve reports as a failed retrieval (`source.http_not_found`) and never caches as empty. `/service/testseite-rest` marks REST v01 as a draft (*`Entwurf, Feldnamen können sich noch ändern`*) and publishes a per-request cap of 500,000 rows and 120 seconds (single-station queries remain far below both caps).
  - **Terms, licence, and citation:** `rr.describe("de_rlp")` carries `license = "CC BY 4.0"` and `citation = null` (causing successful `rr.fetch(...)` calls to emit informational `('info', 'provenance.citation_not_established')`). Wasserportal's `lizenz-und-quellenangaben` page declares `CC BY 4.0` and prints a parameterized German attribution template; leftover upstream pages still carry `[LIZENZ]` on `/service/testseite-rest`, an older non-modification clause on `/wasserportal-rlp/nutzungsbedingungen`, and a stale `cc-nc-3.0` string on an old GeoPortal RLP WMS entry.

---

## 3. Settled Step 7 Scope and Decisions

### 3.1 Full Provider Page (`docs/providers/de_rlp.md`)
Replace the Step 2 stub completely, following [`docs/AGENTS.md`](../../docs/AGENTS.md) and [`docs/maintenance/provider-ports.md#7-user-documentation`](../../docs/maintenance/provider-ports.md#7-user-documentation):
- **Prose rules:** Clear, factual hydrology voice; zero em dashes (`\u2014`) and zero spaced double hyphens (`--`); zero internal implementation names (such as `product_id` or `result.outcomes`) in user prose; do not repeat RivRetrieve's default pacing numbers (`1.0 s`, `max_in_flight=1`) in body prose (link to `../request-policies.md` and `rr.policy("de_rlp")`).
- **Opening summary table:** Remove the Step 2 "Port in progress" admonition. Keep the shared summary table shape with `Request policy` directly after `Credentials`, updated station count description (`138` state river gauges; availability depends on station and quantity), `CC BY 4.0` licence link, and official Wasserportal links.
- **Verified practical examples (settled Q1):**
  1. **Opening live-style retrieval example:** Station **`2718040300`** (*Altenahr* on the *Ahr*), retrieving 5 days of daily mean discharge (`2026-12-14` to `2026-12-18`) via `rr.find(provider="de_rlp", station="2718040300", quantity="discharge", frequency="P1D")` and `rr.fetch(selection, start="2026-12-14", end="2026-12-18", cache="bypass")`, printing a CSV preview (`time`, `time_zone`, `value`, `unit`), row count (`5`), and `[(issue.severity, issue.code) for issue in result.issues]` (`[('info', 'provenance.citation_not_established')]`). Exact output must match the retained capture `retrieval_web/de-rlp-ret-ptm-q-2718040300` (checked on `2026-12-19`), with clear prose explaining `time_zone = "unknown"`, the informational citation issue, and why a later live run need not reproduce the exact same values.
  2. **Short offline discovery snippet:** A concise offline block using `rr.series(...)` and `rr.metadata(...)` (matching `docs/providers/ie_opw.md`) so users can inspect available series, per-station stage `vertical_datum`, and `pnp` gauge-zero elevation without network calls.
- **Verbatim 6-column `"What you can retrieve"` table:** Exact header:
  `| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |`
  covering all four admitted products (`PTM/Q`, `PTM/W`, `P15/Q`, `P15/W`), explaining `cm -> m` conversion, `Unknown` statistic for `P15`, no separate `variant` parameter, no observation annotations, `pnp` metadata & `Burgen 2` outlier, and null / absent / negative / raw-artifact behavior.
- **Sections matching sibling provider pages (`de_pegelonline.md` / `ie_opw.md`):**
  - `## Who measures, and who publishes` (LfU RLP / Datenzentrale WWV, 138 state gauges, `EPSG:25832 -> EPSG:4326`, zero overlap with `de_pegelonline`, explicitly excluded WFS-only / `P15`-only / `AKSAM` / `tageswerte` routes).
  - `## What you can retrieve` (6-column table, units, datums, `pnp` & `Burgen 2` outlier, raw-data caveats, missing/null/negative values).
  - `## Time, rolling retention, and API limits` (`time_zone = "unknown"` & `rr.to_utc()` refusal, ~2-year `PTM` / ~91-day `P15` rolling windows, unresolved gaps & `cache="reuse"`, `HTTP 404` non-caching, draft-API notice, 500,000-row / 120 s publisher cap).
  - `## Terms and citation` (verbatim German `CC BY 4.0` grant and attribution template from `lizenz-und-quellenangaben`, unofficial English explanation, transparent disclosure of leftover page notices on `testseite-rest` / `nutzungsbedingungen` / GeoPortal WMS, and a clearly labeled RivRetrieve **suggested citation**).
  - `## Sources` (checked publisher pages + links to the private verification archive and `#1302`).

### 3.2 Navigation and Cross-References
- **`docs/README.md`:** Add `- [Germany (Rhineland-Palatinate): LfU RLP Wasserportal](providers/de_rlp.md)` under `## Providers`, directly after `Germany: PEGELONLINE`.
- **`mkdocs.yml`:** Add `- Germany (Rhineland-Palatinate, LfU RLP): providers/de_rlp.md` under `nav -> Providers`, directly after `Germany (PEGELONLINE)`.
- **`docs/station-metadata.md`:** Add an LfU RLP `CC BY 4.0` data-rights bullet under `## Data rights` linking `[LfU RLP's terms](providers/de_rlp.md#terms-and-citation)`.

### 3.3 Automated Documentation Contract & Recorded-Example Tests (`tests/test_de_rlp_documentation.py`)
Follow `tests/test_ie_opw_documentation.py` and `tests/test_de_pegelonline_documentation.py`:
- Verify prose rules on `docs/providers/de_rlp.md` (no em dashes `\u2014`, no spaced double hyphens, no `product_id`, no `result.outcomes`).
- Verify navigation and cross-reference links in `docs/README.md`, `mkdocs.yml`, and `docs/station-metadata.md`.
- Verify packaged catalogue counts (`138` stations, `552` `station_products`, `501` `available`, `51` `unknown`, `0` `unavailable`, metadata states including `Burgen 2` `88977.0`, `rr.describe("de_rlp")` `license == "CC BY 4.0"` and `citation is None`).
- Parse and verify the exact 6-column `"What you can retrieve"` table against `PRODUCT_SPECS` (`series.py`) and the packaged catalogue across all 4 products.
- Execute both documented Python snippets inside `@pytest.mark.recorded("maintenance/observations/de_rlp/retrieval")`:
  - First snippet executes against genuine retained `retrieval_web/de-rlp-ret-ptm-q-2718040300` (with strict URL/SHA-256 replay) and matches the documented `Output:` block byte-for-byte.
  - Second snippet executes offline with network sends forbidden and verifies returned `rr.series(...)` and `rr.metadata(...)` DataFrames.

### 3.4 Explicit Exclusions & Settled Decisions
- **Skip `tests/benchmarks/live_parsing.py` (settled Q2):** Do not add `de_rlp` to `tests/benchmarks/live_parsing.py`. That benchmark tracks 12 representative parser architectures; recent single-station ports (`de_pegelonline`, `ie_opw`, `be_wal`, `bg_nimh`, `it_arpae`, `ee_est`, `si_arso`, `co_ideam`, `at_ehyd`) are intentionally omitted, and `de_rlp` parses small flat JSON arrays (`~74 KB` `PTM`, `~900 KB` `P15`) via the shared mapping pipeline.
- **No runtime code changes:** Do not modify `src/rivretrieve/_internal/providers/de_rlp/` or shared runtime modules.
- **No new private archive collection:** Reuse `maintenance/observations/de_rlp/retrieval` (`de_rlp-retrieval-2026-12-19-v1`) already registered and verified in Steps 4 to 6.
- **Step 8 (`#1359`) remains untouched:** Do not open a PR against `main` or begin Step 8 manual final review.

---

## 4. Straight-Through Gate and Hard Invariants

- **Straight-through delivery gate (settled Q3):** If all documentation tests, `test_documentation.py`, `scripts/generate_reference.py --check`, `docs/scripts/metadata_fields.py --check`, `mkdocs build --strict` (when available in the environment), controlled `verify.py` certification covering `tests/test_de_rlp_documentation.py`, `ruff`/`ty`, and independent PR review pass cleanly with zero defects, proceed straight through merge to `port/de-rlp`, post-merge checks, updating `#870` (`Step 7 #1358 complete; ready for Step 8 #1359`, keeping `- [ ] 🚧`), and closing `#1358` (stopping before Step 8 `#1359` manual review). Pause and report immediately on any unexpected failure or defect.
- **Hard invariants:**
  - Target **`port/de-rlp`**, never `main`.
  - Never include GitHub auto-closing keywords targeting `#1358` or `#1302` in PR titles, bodies, commit messages, or merge payloads; close `#1358` manually only after post-merge verification.
  - Never leak raw private HTTP bodies, receipts, or local filesystem paths into public docs, PRs, or issues.
  - Delete any temporary `verify.py` output directories immediately after inspecting results.

---

## 5. Externally Observable Evidence of Success

1. Complete `docs/providers/de_rlp.md`, navigation entries in `docs/README.md` and `mkdocs.yml`, data-rights bullet in `docs/station-metadata.md`, and `tests/test_de_rlp_documentation.py` merged to **`port/de-rlp`** (with zero runtime edits).
2. `pytest --logic-only` on `tests/test_documentation.py`, `tests/test_de_rlp_documentation.py`, and `de_rlp` tests passes cleanly; `ruff check`, `ruff format --check`, `ty check`, `scripts/generate_reference.py --check`, `docs/scripts/metadata_fields.py --check`, and `mkdocs build --strict` (if installed) pass cleanly.
3. Controlled `verify.py` passes against the final reviewed `port/de-rlp` commit and `RivRetrieve/verification-evidence` `main` covering `tests/test_de_rlp_documentation.py` (verifying the documented live-style example output byte-for-byte against retained `de-rlp-ret-ptm-q-2718040300`).
4. Independent PR review approves the PR, CI is green, `closingIssuesReferences` is empty, `#870` reflects `Step 7 #1358 complete; ready for Step 8 #1359` (keeping `- [ ] 🚧`), `#1358` is closed as `COMPLETED`, `#1302` stays `OPEN`, disposable worktree/branch and scratch files are cleaned up, and retained `port/de-rlp` checkout is fast-forwarded cleanly for Step 8 (`#1359`).
