# Germany (Bavaria): LfU GKD Bayern (`de_bayern`) provider port (Steps 1–8)

Deliver the complete **Bavaria LfU Gewässerkundlicher Dienst Bayern (`de_bayern`, `https://www.gkd.bayern.de/`)** `LiveStages` provider port on the dedicated **`port/de-bayern`** branch, progressing through **Steps 1–7** of [docs/maintenance/provider-ports.md](../../docs/maintenance/provider-ports.md) and preparing **Step 8 (Final manual review)** for explicit reviewer approval before merging into `main`.

This vision covers [issue #876](https://github.com/RivRetrieve/RivRetrieve/issues/876) (tracked in [issue #870](https://github.com/RivRetrieve/RivRetrieve/issues/870)). Verified completion of Steps 1–8 and merge of `port/de-bayern` into `main` completes #876; publishing this vision alone does not.

Follow [docs/maintenance/provider-ports.md](../../docs/maintenance/provider-ports.md), [docs/maintenance/testing.md](../../docs/maintenance/testing.md), and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md) throughout. **Target `port/de-bayern` as the base branch for all PRs in Steps 1–7 (including user documentation).** Do **not** merge `port/de-bayern` into `main` until Step 8 manual review is explicitly approved.

## Why this matters

Bavaria is one of Germany's largest hydrological regions, with multi-decade and century-long river records (stage back to 1882, discharge back to 1900, water temperature back to 1980) and direct 1-to-1 station correspondence (`DE2*`) with `CAMELS-DE`. Unlike federal `de_pegelonline` (rolling ~31-day window), GKD Bayern serves full historical archives with 100% `EPSG:4326` station coordinates (no `pyproj` required).

## Settled scope and constraints

- **Access kind (`LiveStages`):** Unauthenticated HTTPS `GET` (no credentials or API key). GKD Bayern's `/de/impressum` explicitly states that no official public JSON, CSV, or XML API exists.
- **Strictly forbidden routes (`robots.txt`):** `https://www.gkd.bayern.de/robots.txt` (*Stand: April 2026*) explicitly disallows `/webservices/`, `/{de,en}/downloadcenter/enqueue_download`, and `/{de,en}/downloadcenter/download`. Never request, probe, or automate these paths.
- **Allowed routes:**
  - Embedded `LfUMap.init({"pointer": [...]})` JSON arrays on `/de/fluesse/{abfluss,wasserstand,wassertemperatur}` (`EPSG:4326` coordinates, 8-digit station IDs, names, rivers, per-product `uri`, `dl`, and `v` flags).
  - Per-station *Stammdaten* HTML pages (`/de/fluesse/{product}/{region}/{slug}-{id}`) and read-only `/download?wertart={tmw|ezw}` info pages (without posting to `/de/downloadcenter/`) for offline catalogue enrichment.
  - Stateless HTML `<table class="tblsort">` observation routes: `.../jahreswerte/tabelle?beginn=DD.MM.YYYY&ende=DD.MM.YYYY` (daily tables) and `.../messwerte/tabelle?beginn=DD.MM.YYYY&ende=DD.MM.YYYY` (sub-daily tables).
- **Parser precedent:** Use Python's stdlib `html.parser.HTMLParser` with strict structural validation (matching HTML-table observation parsing in `si_arso` at `src/rivretrieve/_internal/providers/si_arso/parse.py`, plus `ch_foen` and `pl_imgw`) — never regex for HTML tables and no new third-party dependencies.
- **Licensing & station eligibility (`dl == "2"` only):** Restrict v1 to download-enabled (`dl == "2"`) river stations aligned with GKD's **CC BY 4.0** *"Download-Daten"* licence (verbatim attribution: `Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de`). Because `LfUMap.init` sets `dl=None` on `/de/fluesse/wassertemperatur`, verify download eligibility per station on `/download` and admit only download-enabled river temperature gauges. Do not use LfU's stale `CC BY-SA 4.0` INSPIRE shapefile (`pegel_epsg4258_shp.zip`).
- **No agency correspondence in Step 1:** Proceed on the published `/de/impressum` and `robots.txt` (*öffentlicher Datenauftrag*) without emailing LfU; never send external correspondence without explicit maintainer authorization.
- **Request pacing:** Use RivRetrieve's shared default transport pacing unless Step 1/4 live probes reveal throttling, `Retry-After`, or a server-load warning.
- **Quantities & resolutions (all available):**
  - `discharge` (`m³/s` → `m3/s`), `stage` (`cm` → `m`, `vertical_reference="gauge_zero"`), and `temperature` (`°C` → `degC`).
  - **Daily (`jahreswerte/tabelle`):** All three published daily statistics (`mean`, `max`, `min`) for all three quantities, delivered in one 4-column HTML table per request (column 2 is `Wassertemperatur [°C]` for temperature vs `Mittelwert [...]` for discharge/stage).
  - **Sub-daily (`messwerte/tabelle`):** `Einzelwerte` for all three quantities, leaving `frequency`, `statistic`, and `time_zone` unestablished (`EvidenceFact()` / `EvidenceState.NOT_ESTABLISHED` or `EvidenceState.SOURCE_SILENT`) wherever cadence or time-zone semantics are mixed or unestablished across the network.
- **Special stations & series annotations:**
  - Include `dl == "2"` `(virtuell)` computed total-river discharge stations (e.g., `16005703` *München (virtuell)*) and cross-border river gauges published on `/de/fluesse/{abfluss,wasserstand,wassertemperatur}` (documenting overlap with `at_ehyd` and `de_pegelonline`).
  - Define `de_bayern.series` (`AnnotationScope.SERIES`, following `at_ehyd.series`, `ar_ina.series`, and `si_arso.series`) exposing verified source attributes (`is_virtual_gauge`, `operator`, verbatim `Pegelnullpunktshöhe` string). Separate numeric gauge-zero height (`station_metadata` `elevation` role) from vertical datum identifier (`PhysicalFacts.vertical_datum`, as in `de_pegelonline`). Do **not** invent an observation-level `Prüfstatus` annotation since HTML `/tabelle` responses omit it.
- **Explicit exclusions:** Non-download-enabled stations (`dl != "2"` on discharge/stage, or download-disabled water-temperature stations on `/download`); the two `v="S"` flood-retention/lake-stage gauges (`11606353`, `13134055`, both `dl="0"` and mislabelled `[cm]` while publishing `m ü. NHN`, with a defensive `v="S"` guard in Step 2); standing-water lakes (`/de/seen/*`); subsurface karst springs (`/de/grundwasser/quellschuettung`); suspended sediment (`/de/fluesse/schwebstoff`); irregular chemistry grab-sample temperature (`/de/fluesse/chemie`); and derived `statistik` tables.

## Required execution steps (Steps 1–8 on `port/de-bayern`)

Execute Steps 1–7 in order on **`port/de-bayern`**, keeping one continuing research record and retained genuine evidence in the private `RivRetrieve/verification-evidence` repository across all steps:

### Step 1 — Source, scope and access
- Fetch the latest body of tracker [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) immediately before editing, change `- [ ]` to `- [ ] 🚧` on the `de_bayern` line, and append `*(in progress on port/de-bayern, #876)*` (preserving the rest of the line and all other entries).
- Open the continuing research record for `de_bayern` in `RivRetrieve/verification-evidence` (checking first that none exists) and retain genuine dated recordings of: `robots.txt`, `/de/impressum`, `/de/fluesse/{abfluss,wasserstand,wassertemperatur}`, representative *Stammdaten* and read-only `/download?wertart={tmw|ezw}` pages (including WT download-eligibility verification and a `(virtuell)` gauge), daily and sub-daily HTML `/tabelle` responses across all three quantities (including historical windows, `--` missing cells, negative stage if present, and a DST-transition Sunday witness), and observed rate-limit/header behavior.

### Step 2 — Station catalogue and metadata
- Build a reproducible format-version-3 packaged catalogue (`generate_catalogue.py`, `origins.py`, `format.json` with `provenance_sha256`, `products.parquet`, `stations.parquet`, `station_metadata.parquet`, `station_products.parquet`, `source_series.parquet`, `physical_facts.parquet`, `series_claims.parquet`, `provider.json` matching `verified_catalogue_terms` verbatim, `provenance.json`, five `provenance_*.parquet` tables, and `croissant.json`).
- Populate `EPSG:4326` coordinates and per-`(station_id, product)` `uri` slugs from each product's own `LfUMap.init` array (never synthesize slugs across products — e.g., `10091008` uses `passau-10091008` for stage vs `passau-donau-10091008` for water temperature).
- Enrich offline from allowed *Stammdaten* and read-only `/download?wertart={tmw|ezw}` pages at polite pacing, projecting drainage area and numeric gauge-zero height into RivRetrieve's canonical `station_metadata` roles (`drainage_area`, `elevation`), enforcing `dl == "2"` (and verified WT download eligibility), and defensively excluding `v="S"`.

### Step 3 — Series identity and physical meaning
- Define `SourceIdentity`, `PhysicalFacts`, `SeriesMapping`, and `de_bayern.series` (`AnnotationScope.SERIES`) with verified descriptions (no placeholders) and official `http`/`https` `reference_url` links.
- Verify daily `Maximum`/`Minimum` definitions before setting `temporal_support` (keep unknown if unestablished); evaluate `PhysicalFacts.vertical_datum` alongside `de_bayern.series`; verify temporal/DST behavior across multiple stations and products before asserting any provider-wide temporal claim.

### Step 4 — Retrieval behavior
- Establish windowing (`beginn`/`ende` `DD.MM.YYYY`, inclusive), empty-response vs error HTML detection, `--` unmeasured/null preservation (never coerce to `0.0`), negative stage preservation, and explicit handling of upstream sub-daily DST-transition anomalies (summer `+1 h` `MEZ`→`MESZ` shift and 92-vs-96-row double-DST collisions; never silently fabricate missing rows or guess offsets).
- Use `narrow_payload_for_pair` / `SourceAcquisition.interpretations` if acquisition inspects responses, and share one acquired daily HTML payload across `mean`, `max`, and `min` for a `(station, quantity, window)`.

### Step 5 — Provider integration
- Register `de_bayern` in `BUILTIN_PROVIDER_IDS` (`src/rivretrieve/_internal/provider_manifest.py`) with lazy `LiveStages(stages_loader=...)` in `declaration.py` (no eager `fetch`/`parse`/`config` imports).
- Wire `service_policies` (`PublisherServicePolicy`), `SourceRequestPlanner`, and `build_publisher_transport(resolve_service_policy(...))` + `close_transport` (respecting the `TID251` lint boundary against direct HTTP client imports in provider modules).
- Implement `SharedParseProvider` (`parse_group` / `parse_mapped_group`) so co-acquired daily `mean`/`max`/`min` decode the shared HTML table once via stdlib `HTMLParser`, plus focused unit and replay tests.

### Step 6 — Verification
- Pass `tests/test_catalogue_origin_certification.py`, `tests/test_catalogue_lazy_pushdown.py`, `tests/test_catalogue_evidence_api.py`, lazy declaration import checks, wheel/sdist distribution content checks, and `tests/benchmarks/catalogue_discovery.py` (if applicable).
- Verify genuine retained responses across all supported routes and stratified probes (including DST transitions).
- Run a reproducible bounded `CAMELS-DE` comparison (10-gauge random sample default, counting only gauges with `n > 0` overlapping non-null pairs, accounting for `CAMELS-DE`'s `< 0` stage filter) and test genuine retrieval near earliest-available dates for at least one long-running station. Archive all figures, methods, and findings in `RivRetrieve/verification-evidence`.

### Step 7 — User documentation
- Write `docs/providers/de_bayern.md` on `port/de-bayern` following existing provider pages and the exact verbatim `"What you can retrieve"` table header:
  `| Quantity filter | Source field / \`variant\` | Frequency | Statistic | Source unit | Returned unit |`
- Include a verified practical example, CC BY 4.0 attribution (`Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de`), `de_bayern.series` annotations, cross-border overlap with `at_ehyd`/`de_pegelonline`, absence of `Prüfstatus` on HTML tables, and sub-daily `MEZ`/`MESZ` + double-DST caveats.

### Step 8 — Final manual review and merge to `main` (stop gate)
- Bring `port/de-bayern` up to date with `main`, review shared-engine and guide changes since branching, adapt if needed, and rerun affected Step 6 verification.
- Open a **separate Step 8 manual-review issue** (left unassigned until Step 7 finishes) linking the port branch, verification evidence, and user docs, and **stop** for explicit reviewer approval.
- Merge `port/de-bayern` into `main` **only after explicit reviewer approval**, then update tracker [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) from `- [ ] 🚧` to `- [x]` with the merged PR number.
