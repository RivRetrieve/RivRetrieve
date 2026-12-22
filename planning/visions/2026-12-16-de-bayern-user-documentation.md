# Germany (Bavaria) LfU GKD Bayern (`de_bayern`) Step 7: User Documentation

**Program:** [RivRetrieve/RivRetrieve#876](https://github.com/RivRetrieve/RivRetrieve/issues/876) (tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
**Effort issue:** [RivRetrieve/RivRetrieve#1225](https://github.com/RivRetrieve/RivRetrieve/issues/1225). Delivering this vision completes `#1225` and leaves `#876` open for Step 8 (final alignment and merge to `main`).
**Target branch and merge policy:** Target **`port/de-bayern` (never `main`)** and merge via **`--merge` (never `--squash`)** using neutral issue references (`Refs #1225`).

## Outcome

Replace the Steps 2 to 5 placeholder at `docs/providers/de_bayern.md` with a complete, clear, user-facing provider guide that lets a hydrologist with basic Python knowledge discover, retrieve, and correctly interpret Bavaria LfU GKD Bayern (`de_bayern`) river observations and their limits without reconstructing the maintainer investigation. Back every documented claim and worked example with executable offline and recorded checks in `tests/test_de_bayern_documentation.py`, and align the two small cross-file documentation references in `docs/station-metadata.md` and `README.md`.

This step executes [Step 7: User documentation](../../docs/maintenance/provider-ports.md#7-user-documentation) on top of Step 6 (`#1224`, merged on `port/de-bayern` at `cdaa07db` via `#1282` and recorded in `RivRetrieve/verification-evidence` `main` at `4fe8579` via `#224` and `#226`).

## Starting State and Key Repository Facts

- **`port/de-bayern` HEAD (`cdaa07db`, Step 6 `#1282`):**
  - `de_bayern` is a verified `LiveStages` provider (`593` flowing river stations, `4,940` available series across `12` admitted products, `2,176` unknown station-product pairs, `7,116` total rows in `station_products.parquet`) with unified `PublisherServicePolicy(service_id="de_bayern.gkd", minimum_interval_seconds=1.0, max_in_flight=1)`.
  - Navigation and generated tables are already wired: `mkdocs.yml`, `docs/README.md`, `docs/scripts/coverage_map.py`, `docs/_generated/reference-tables.md`, `README.md`, and the `docs/station-metadata.md` fields table all include `de_bayern`.
  - `docs/providers/de_bayern.md` is still the Steps 2 to 5 placeholder: it uses an outdated 4-row header box, states that verification and the full user guide follow in Steps 6 to 7, lacks a verified worked retrieval example with printed output, uses a non-standard product table header instead of the mandatory verbatim Step 7 header, and omits user-facing operational, DST, historical-reach, citation, and sources sections.
  - `docs/station-metadata.md` (lines 394 to 413) lists CC BY 4.0 and share-alike attribution notes for peer providers (`cl_dga`, `co_ideam`, `ee_est`, `ie_opw`, `it_arpae`, `lt_lhmt`, `be_wal`) but does not yet list `de_bayern`.
  - `README.md` (line 56) currently labels `de_bayern` as `Germany` rather than `Germany (Bavaria)` (unlike `Belgium (Wallonia)` on line 43, `Italy (Emilia-Romagna)` on line 59, `docs/README.md`, and `mkdocs.yml`), and line 78 notes dual-service overlap for France (`fr_hubeau` / `fr_hydroportail`) without a parallel note for Germany (`de_bayern` / `de_pegelonline`).
  - `tests/test_de_bayern_documentation.py` does not exist yet.
- **Retained evidence baseline (`RivRetrieve/verification-evidence` `main` at `4fe8579`):**
  - All `101 / 101` staged retrieval captures under `maintenance/observations/de_bayern/retrieval` are audited and bound, including `access_web/daily-q-11944004-2024` (exact wire match for `start="2024-01-01", end="2024-12-31"` on `11944004` *Achsheim / Schmutter*, 366 leap-year days, zero nulls). No new live GKD Bayern requests are needed for Step 7.

## Settled Decisions and Scope

### 1. Provider User Guide (`docs/providers/de_bayern.md`)

Follow [docs/AGENTS.md](../../docs/AGENTS.md) and [provider-ports.md §7](../../docs/maintenance/provider-ports.md#7-user-documentation) (plain-language hydrology prose, zero em-dashes `\u2014`, zero spaced double-hyphens, zero internal tokens such as `product_id` or `result.outcomes`, no maintainer audit diary or local paths):

- **Header and summary table:** Include the standard `[Documentation index](../README.md) · [Usage](../usage.md)` breadcrumb and 10-row provider summary box (`Provider`, `Country`, `Published by`, `Read from`, `Quantities`, `Stations in the catalogue`, `Station metadata`, `Credentials`, `Licence stated by LfU / GKD Bayern`, `Agency documentation`).
- **Single worked retrieval example:** Lead with one daily mean discharge retrieval on `11944004` (*Achsheim* on *Schmutter*, `start="2024-01-01"`, `end="2024-12-31"`, `cache="bypass"`), showing `rr.find`, `rr.fetch`, a 3-row CSV preview, row count (`366`), `result.issues` (`()`), and `rr.series(result, annotations=True)` (`is_virtual_gauge`, `operator`), followed by an exact `Output:` block verified byte-for-byte via `ReplayTransport` against `access_web/daily-q-11944004-2024`. Explain what the output shows, note that a successful example does not guarantee continuous coverage across other dates or stations, explain `cache="bypass"` vs `cache="reuse"` / `cache="refresh"`, and link `../usage.md`.
- **Offline discovery snippet:** Include a compact offline block (`rr.find`, `rr.series`, `rr.metadata`, `rr.policy("de_bayern")`) matching `docs/providers/it_arpae.md`.
- **`## Who measures, and who publishes`:**
  - Describe LfU / GKD Bayern, regional *Wasserwirtschaftsämter (WWA)*, plus federal *Wasserstraßen- und Schifffahrtsämter (WSA)* and third-party operators included inside GKD's CC BY 4.0 *Download-Daten* pool.
  - Summarize the 593-station flowing-river catalogue (`529` discharge, `550` stage, `156` water temperature; `9` `(virtuell)` composite-summation gauges; cross-border gauges retained; `v == "S"` impoundment gauges `11606353` and `13134055`, non-downloadable `dl != "2"` entries, and non-river GKD layers excluded; inactive `24569000` *Bischbrunn* stage remains `unknown`).
  - Include a concise 2 to 3 sentence distinction against `de_pegelonline` (Bavaria regional multi-decade archive with unknown time zone vs Germany federal waterways ~31-day rolling telemetry with explicit `Europe/Berlin` offsets, noting that a few federal-waterway gauges in Bavaria such as Passau and Schweinfurt appear in both providers under separate identifiers and series).
- **`## What you can retrieve`:**
  - Use the mandatory verbatim 6-column table header:
    ```markdown
    | Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
    ```
    covering all 12 admitted products (daily mean, max, min and sub-daily across discharge, stage, and water temperature).
  - Explain that `variant` is `null` (filter by `quantity`, `frequency`, and `statistic`, or inspect `published_id` with `rr.series(...)`), and that daily `mean`, `max`, and `min` for a station and quantity share one HTTP `GET` request when co-fetched.
  - Explain stage `cm` to `m` conversion (`÷ 100`) with preserved `source_unit="cm"`, `vertical_reference="gauge_zero"`, per-station `vertical_datum` (`430` `m NHN (DHHN2016)`, `110` `m NN (DHHN12)`, `9` `m NN (Alt_System)`, `1` unknown on `24118355` *Großrehmühle*), and preservation of genuine negative stage values (such as `-0.53 m` at `10039802` *Donauwörth*).
  - Explain that GKD's `--` cells remain explicit `null` values distinct from absent rows, and explain chunking plus polite pacing: RivRetrieve chunks daily requests into 5-year spans and sub-daily requests into 31-day spans (with a 1-day lookback to recover summer `00:00` to `00:45` rows), paces requests serially (`1.0 s`, `max_in_flight=1` via `rr.policy("de_bayern")`), and benefits strongly from `cache="reuse"` for multi-year work because GKD's upstream firewall rejects aggressive request bursts.
- **`## Source annotations`:**
  - Document `de_bayern.series` (`is_virtual_gauge` and `operator`) accessed via `rr.series(result, annotations=True)` or `rr.annotations(result, schema="de_bayern.series")`.
  - Explicitly state that GKD Bayern HTML `/tabelle` routes publish no per-row `Prüfstatus` quality-flag column, so no observation-level annotation schema is declared.
- **`## Time, historical reach, and availability limits`:**
  - State clearly that `time_zone` is `unknown` on both daily and sub-daily series (`rr.to_utc()` refuses `unknown` rather than guessing), daily `day_definition`, `timestamp_anchor`, and max/min `temporal_support` remain `unknown`, and sub-daily `frequency` remains `unknown` because cadence varies across stations and over time.
  - Document transition-Sunday DST anomalies returned verbatim: spring-forward jumps directly from `01:45` to `04:00` (missing the `02:00` to `03:45` window) and autumn-fallback publishes a single un-disambiguated `02:00` to `02:45` block (`92` rows instead of `100`).
  - Document century-scale historical reach (`1900` to `1904` verified on `24022003` *Schweinfurt Neuer Hafen / Main*, whose published `Datenbestand` begins `01.11.1899`; `1901` to `1905` daily and `1980` sub-daily on `11402001` *Kempten / Iller*).
  - Document station coordinates (`crs="unknown"` because GKD Bayern states no CRS on `/de/fluesse/*`), `rr.metadata` four roles (`station_name`, `water_body_name`, `drainage_area`, and `elevation` as gauge-zero altitude rather than ground elevation, with `Geländehöhe` withheld on the 25 water-temperature-only gauges), and the distinction between empty historical windows and failed or firewall-rejected responses.
- **`## Terms and citation`:**
  - Quote the verbatim German CC BY 4.0 *Download-Daten* text from `/de/impressum` with an explicit unofficial English explanation and the verbatim required attribution (`Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de`).
  - Provide a clearly labeled **Suggested citation** (distinguishing RivRetrieve's suggested wording from LfU's own text) that notes RivRetrieve's stage `cm` to `m` conversion.
  - Note the boundary between general webpage copyright on `/de/impressum` and CC BY 4.0 on downloadable hydrological data.
- **`## Sources`:**
  - List verified official GKD Bayern, LfU, and CC BY 4.0 URLs checked on `2026-12-16`, note the catalogue snapshot counts (`593` stations, `4,940` available series as of `2026-12-04`) and example verification caveat, and link the private verification archive.

### 2. Cross-File Documentation Alignments

- **`docs/station-metadata.md`:** Add a `de_bayern` CC BY 4.0 attribution bullet to the provider terms list (lines 394 to 413) linking `providers/de_bayern.md#terms-and-citation`.
- **`README.md`:** Align `de_bayern`'s country label on line 56 from `Germany` to `Germany (Bavaria)` and add a parallel 1-line footnote alongside line 78 noting that a federal-waterway gauge in Bavaria can appear under both `de_bayern` and `de_pegelonline` with separate station identifiers and series.
- Keep `mkdocs.yml`, `docs/README.md`, and `docs/_generated/reference-tables.md` current (`scripts/generate_reference.py --check`).

### 3. Executable Documentation Test Suite (`tests/test_de_bayern_documentation.py`)

Follow `tests/test_it_arpae_documentation.py` and `tests/test_ee_est_documentation.py`:

- **Offline socket-denied test:** Verify zero em-dashes (`\u2014`), zero spaced double-hyphens, zero internal tokens (`product_id`, `result.outcomes`), valid Python syntax across all code blocks, offline execution of the discovery block and selection portion of the lead retrieval example, exact catalogue counts (`593` stations, `4,940` available series, `12` products, exact 12-row `"What you can retrieve"` table-to-catalogue verification), CC BY 4.0 descriptor licence/citation check, and cross-file presence in `docs/README.md`, `mkdocs.yml`, `docs/station-metadata.md`, and `README.md`.
- **Recorded retrieval test (`@pytest.mark.recorded("maintenance/observations/de_bayern/retrieval")`):** Execute the lead Python retrieval block against retained `access_web/daily-q-11944004-2024` via exact `ReplayTransport` and assert exact `stdout == Output`, single HTTP call, and CC BY 4.0 / LfU provenance on `result.provenance`.

## Explicit Exclusions (Deferred to Step 8)

- **No provider runtime or catalogue artifact changes:** Step 7 edits documentation and documentation tests only.
- **No edits to `docs/providers/de_pegelonline.md`:** `de_pegelonline` is maintained on its own branch.
- **No new live GKD Bayern captures:** Existing audited `access_web/daily-q-11944004-2024` in `RivRetrieve/verification-evidence` suffices.
- **No merge to `main`:** Final alignment and merge of `port/de-bayern` to `main` belong to Step 8.

## Externally Observable Evidence of Success

1. `docs/providers/de_bayern.md`, `docs/station-metadata.md`, `README.md`, and `tests/test_de_bayern_documentation.py` are delivered on `port/de-bayern` via a PR merged with `--merge` after independent review (`APPROVE`).
2. Offline doc/lint/typecheck/reference suites pass cleanly: `tests/test_de_bayern_documentation.py` (offline checks), `tests/test_documentation.py`, `tests/test_supporting_documentation.py`, `tests/test_docs_workflow.py`, `scripts/generate_reference.py --check`, `ruff check src tests`, `ty check src`, and `mkdocs build --strict` (where build assets permit, or local strict link/anchor validation).
3. Controlled `verify.py` passes cleanly for `tests/test_de_bayern_documentation.py` against `RivRetrieve/verification-evidence` `main` (`4fe8579`), proving exact recorded stdout parity of the lead retrieval example; temporary `verify.py` scratch outputs are cleaned up after inspection.
4. Effort `#1225` is closed `COMPLETED`, tracker `#870` is updated, and Program `#876` remains open for Step 8.

## Material Risks and Guardrails

- **MkDocs anchor/link drift:** Verify all relative links and `#heading-anchor` fragments with `tests/test_documentation.py` and `mkdocs build --strict` (noting `docs/hooks.py` checks generated explorer/map assets during full `mkdocs build`, so confirm whether `mkdocs build --strict` requires pre-generated local explorer assets or succeeds directly).
- **Wording drift vs delivered code:** Check every numeric count, annotation column, unit label, and caveat directly against `port/de-bayern` catalogue/code rather than copying superseded `#876` or `#1217` drafts.
