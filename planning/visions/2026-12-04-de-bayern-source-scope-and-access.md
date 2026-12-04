# Germany (Bavaria): `de_bayern` source, scope and access (Step 1)

Deliver **Step 1 (Source, scope and access)** for porting **Bavaria's Bayerisches Landesamt für Umwelt (LfU) — Gewässerkundlicher Dienst Bayern (GKD Bayern)** (`https://www.gkd.bayern.de/`) into RivRetrieve as `de_bayern`.

This vision covers Step 1 only: source consolidation, scope confirmation, tracker update, and bounded live access/terms verification with genuine retained evidence in the private `RivRetrieve/verification-evidence` repository. It does **not** authorize catalogue generation, provider code, or documentation implementation (Steps 2–7). Completing this vision delivers Step 1 of [issue #876](https://github.com/RivRetrieve/RivRetrieve/issues/876) and leaves #876 open for Steps 2–8; publishing this vision alone completes neither Step 1 nor #876.

Follow [docs/maintenance/provider-ports.md](../../docs/maintenance/provider-ports.md) and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md). Keep all Steps 1–7 work and PRs (including visions and user documentation) on the dedicated **`port/de-bayern`** branch until Step 8 manual review is explicitly approved and merged into `main`.

## Why this matters

Bavaria is one of Germany's largest hydrological regions, with multi-decade and century-long river records (stage back to 1882, discharge back to 1900, water temperature back to 1980) and direct 1-to-1 station correspondence (`DE2*`) with `CAMELS-DE`. Unlike federal `de_pegelonline` (rolling ~31-day window), GKD Bayern serves full historical archives with 100% `EPSG:4326` station coordinates (no `pyproj` required). Issue [#876](https://github.com/RivRetrieve/RivRetrieve/issues/876) is an exploratory research lead (2026-11-17); Step 1 must independently re-verify its claims and archive genuine source evidence before Steps 2–5 lock in catalogue and engine contracts.

## Settled scope and constraints

### 1. Access route, `robots.txt`, and parser posture (`LiveStages`)

- **Access kind:** `LiveStages` over unauthenticated HTTPS `GET` (no credentials or API key). GKD Bayern's `/de/impressum` explicitly states that no official public JSON, CSV, or XML API exists.
- **Strictly forbidden routes (`robots.txt`):** `https://www.gkd.bayern.de/robots.txt` (*Stand: April 2026*) explicitly disallows `/webservices/`, `/{de,en}/downloadcenter/enqueue_download`, and `/{de,en}/downloadcenter/download`. Never request, probe, or automate these paths.
- **Allowed routes to verify in Step 1:**
  - Embedded `LfUMap.init({"pointer": [...]})` JSON arrays on `/de/fluesse/{abfluss,wasserstand,wassertemperatur}` (`EPSG:4326` coordinates, 8-digit station IDs, names, rivers, per-product `uri`, `dl`, and `v` flags).
  - Per-station *Stammdaten* HTML pages (`/de/fluesse/{product}/{region}/{slug}-{id}`) and read-only `/download?wertart={tmw|ezw}` info pages (without posting to `/de/downloadcenter/`), which Step 2 will use for offline catalogue enrichment (drainage area, gauge-zero elevation, operator, record spans, and water-temperature download eligibility).
  - Stateless server-rendered HTML `<table class="tblsort">` observation routes: `.../jahreswerte/tabelle?beginn=DD.MM.YYYY&ende=DD.MM.YYYY` (daily tables) and `.../messwerte/tabelle?beginn=DD.MM.YYYY&ende=DD.MM.YYYY` (sub-daily tables).
- **Parser precedent (for Steps 2–5):** Use Python's stdlib `html.parser.HTMLParser` with strict structural validation (matching HTML-table observation parsing in `si_arso` at `src/rivretrieve/_internal/providers/si_arso/parse.py`, as well as HTML metadata/index parsing in `ch_foen` and `pl_imgw`) — never regex for HTML tables and no new third-party dependencies.
- **Request pacing:** Use RivRetrieve's shared default transport pacing unless Step 1 or Step 4 live probes observe throttling, `Retry-After`, or an explicit server-load notice. Keep all Step 1 live probes bounded and polite.

### 2. Licensing and station-eligibility boundary

- **Restrict v1 to download-enabled (`dl == "2"`) river stations.** GKD Bayern's `/de/impressum` licenses *"Download-Daten im GKD"* under **CC BY 4.0** (commercial use permitted, required verbatim attribution: `Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de`). Limiting the catalogue to `dl == "2"` stations excludes third-party hydropower, WSV, and other gauges where LfU disabled CSV downloads (`dl != "2"`).
- **Water-temperature eligibility:** Because `LfUMap.init` sets `dl=None` on `/de/fluesse/wassertemperatur`, Step 1 must verify on genuine `/download` info pages how download availability is indicated for river water-temperature stations so Step 2 can enforce the same download-enabled boundary.
- **No agency email in Step 1:** Proceed on the published `/de/impressum` and `robots.txt` (*öffentlicher Datenauftrag*) without contacting LfU in Step 1. Do not send external correspondence without explicit maintainer authorization.
- **Do not use LfU's INSPIRE Shapefile (`pegel_epsg4258_shp.zip`):** It is frozen at 2020-04-29, omits 175+ current stations, carries older `DHHN12` datums, and is licensed `CC BY-SA 4.0` (ShareAlike).

### 3. Products, resolutions, annotations, and exclusions

- **In-scope quantities & resolutions (all available):**
  - `discharge` (`m³/s` → `m3/s`), `stage` (`cm` → `m`, `vertical_reference="gauge_zero"`), and `temperature` (`°C` → `degC`).
  - **Daily (`jahreswerte/tabelle`):** All three published daily statistics (`mean`, `max`, `min`) for all three quantities, delivered in one 4-column HTML table per request (note water temperature's column-2 header `Wassertemperatur [°C]` vs `Mittelwert [...]`).
  - **Sub-daily (`messwerte/tabelle`):** `Einzelwerte` for all three quantities, leaving `frequency`, `statistic`, and `time_zone` unknown (`EvidenceFact()` / `EvidenceState.UNKNOWN`) wherever cadence or time-zone semantics are mixed or unestablished across the network.
- **Special stations & series annotations:**
  - Include `dl == "2"` `(virtuell)` computed total-river discharge stations (e.g., `16005703` *München (virtuell)*) and cross-border river gauges published on `/de/fluesse/{abfluss,wasserstand,wassertemperatur}` (documenting overlap with `at_ehyd` and `de_pegelonline`).
  - Plan a `de_bayern.series` `AnnotationSchema` (`AnnotationScope.SERIES`, following `at_ehyd.series`, `ar_ina.series`, and `fr_hydroportail.series`) for verified attributes such as `is_virtual_gauge`, `operator` (`Betreiber`), and verbatim `Pegelnullpunktshöhe` string (in Steps 2–3, separate the numeric gauge-zero height for `station_metadata`'s `elevation` role from the vertical datum identifier for `PhysicalFacts.vertical_datum`, as in `de_pegelonline`). Do **not** invent an observation-level `Prüfstatus` annotation since HTML `/tabelle` responses omit it.
- **Explicit exclusions:**
  - `dl != "2"` stations (third-party hydropower, WSV, etc. with CSV download disabled).
  - The two `v="S"` flood-retention/lake-stage gauges (`11606353` *Balzhausen HRB Becken* and `13134055` *Kissing / Auensee*), both `dl="0"` and mislabelled `Wasserstand [cm]` while publishing `m ü. NHN` (Step 2 must also include a defensive `v="S"` exclusion guard).
  - Non-river and non-continuous GKD themes: standing-water lakes (`/de/seen/*`), subsurface karst springs (`/de/grundwasser/quellschuettung`), suspended sediment (`/de/fluesse/schwebstoff`), irregular chemistry grab-sample temperature (`/de/fluesse/chemie`), and derived `statistik` tables.

## Step 1 deliverables and evidence of success

Step 1 is complete when all of the following are verified and recorded:

1. **Tracker updated:** In [issue #870](https://github.com/RivRetrieve/RivRetrieve/issues/870), fetch the latest body immediately before editing, change `- [ ]` to `- [ ] 🚧` on the `de_bayern` line, and append `*(in progress on port/de-bayern, #876)*` (preserving the rest of the line and all other entries).
2. **Continuing research record opened:** Create the single continuing research document for `de_bayern` in the private `RivRetrieve/verification-evidence` repository (checking first that none exists) and retain genuine, dated source inputs via the archive's intake process:
   - Live recordings of `https://www.gkd.bayern.de/robots.txt` and `https://www.gkd.bayern.de/de/impressum` verifying current access permissions, CC BY 4.0 licence text, and verbatim attribution string.
   - Live recordings of `/de/fluesse/abfluss`, `/de/fluesse/wasserstand`, and `/de/fluesse/wassertemperatur` confirming `LfUMap.init` JSON structure, `EPSG:4326` coverage, `dl`/`v` counts, and per-product URL slug divergence (e.g., `10091008`: `passau-10091008` vs `passau-donau-10091008`).
   - Small genuine *Stammdaten* and read-only `/download?wertart={tmw|ezw}` HTML examples covering discharge, stage, water temperature (establishing how WT download eligibility is determined), and a `(virtuell)` discharge gauge.
   - Small genuine daily (`jahreswerte/tabelle`) and sub-daily (`messwerte/tabelle`) HTML table responses across all three quantities, including: a historical window, `--` unmeasured cells, a negative stage value if observed, and a DST-transition Sunday witness confirming the upstream summer `+1 h` display shift and 92-vs-96-row double-DST behavior.
   - Explicit record of HTTP status/headers confirming whether any rate-limit headers, throttling, or server-load notices appear.
3. **Open questions handed off cleanly:** Record remaining Step 2–4 questions in the continuing research record (without guessing): exact `temporal_support` for daily `Maximum`/`Minimum`, `PhysicalFacts.vertical_datum` vs `de_bayern.series`, empty-response vs failure HTML shapes, and explicit Step 4 handling of sub-daily DST-transition timestamps.
4. **Public Step 1 handoff:** Post a concise, public-safe Step 1 summary on [issue #876](https://github.com/RivRetrieve/RivRetrieve/issues/876) (no private material or raw third-party responses) confirming readiness for Step 2.

## Downstream roadmap (Steps 2–8 on `port/de-bayern`, out of scope for Step 1)

Subsequent Efforts on `port/de-bayern` follow the remaining steps of [docs/maintenance/provider-ports.md](../../docs/maintenance/provider-ports.md):
- **Step 2:** Format-v3 catalogue builder (`generate_catalogue.py`, `origins.py`, `station_metadata` roles `drainage_area` and `elevation`, `dl == "2"` and `v="S"` guards).
- **Step 3:** Series identity, physical meaning, `de_bayern.series`, and temporal/DST semantics.
- **Step 4:** Retrieval behavior, windowing, `--` null / negative-stage / error semantics, and DST-transition handling.
- **Step 5:** Engine integration (`PublisherServicePolicy`, `SourceRequestPlanner`, `build_publisher_transport` / `TID251`, lazy `LiveStages(stages_loader=...)`, `SharedParseProvider` `parse_group`, stdlib `HTMLParser`, tests).
- **Step 6:** Verification (`test_catalogue_origin_certification.py`, `test_catalogue_lazy_pushdown.py`, stratified DST probes, bounded `CAMELS-DE` comparison with `n > 0` overlapping pairs accounting for `CAMELS-DE`'s `< 0` stage filter, far-back historical-depth checks).
- **Step 7:** User documentation (`docs/providers/de_bayern.md` using the shared layout verbatim).
- **Step 8:** Separate manual-review issue (unassigned until Step 7 finishes), alignment of `port/de-bayern` with `main`, explicit reviewer approval, merge to `main`, and ticking `- [x]` in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870).
