# Germany (Bavaria): LfU GKD Bayern (`de_bayern`) provider port

Port **Bavaria's Bayerisches Landesamt für Umwelt (LfU) — Gewässerkundlicher Dienst Bayern (GKD Bayern)** (`https://www.gkd.bayern.de/`) into RivRetrieve as `de_bayern`, delivering an evidence-backed `LiveStages` integration for river discharge, stage, and water temperature across Bavaria's download-enabled (`dl == "2"`) hydrometric network.

This vision captures the confirmed scope and constraints from the design discussion for [issue #876](https://github.com/RivRetrieve/RivRetrieve/issues/876) (tracked in [issue #870](https://github.com/RivRetrieve/RivRetrieve/issues/870)). Verified completion of the full provider port through Step 8 approval and merge to `main` completes #876; publishing this vision alone does not.

Follow [docs/maintenance/provider-ports.md](../../docs/maintenance/provider-ports.md), [docs/maintenance/testing.md](../../docs/maintenance/testing.md), and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md) throughout. Before starting Step 1, update the `de_bayern` entry in tracker [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870), create and push the dedicated `port/de-bayern` branch from the latest `main`, and target `port/de-bayern` for all Steps 1–7 PRs. Keep `port/de-bayern` aligned with `main` before Step 8 manual review, and merge into `main` only after Step 8 approval.

## Why this matters

Bavaria is one of Germany's largest hydrological regions, with multi-decade and century-long river records (stage back to 1882, discharge back to 1900, water temperature back to 1980) and direct 1-to-1 station correspondence (`DE2*`) with `CAMELS-DE`. Unlike federal `de_pegelonline` (rolling 31-day window only), GKD Bayern publishes full historical archives alongside recent observations, with 100% `EPSG:4326` station coordinates available without `pyproj`.

## Settled scope and decisions

### 1. Access route and parsing strategy (`LiveStages`)

- **No official public API exists.** GKD Bayern's `/de/impressum` explicitly states that no public JSON, CSV, or XML API is currently available.
- **Forbidden routes (`robots.txt`):** `https://www.gkd.bayern.de/robots.txt` (*Stand: April 2026*) explicitly disallows `/webservices/`, `/{de,en}/downloadcenter/enqueue_download`, and `/{de,en}/downloadcenter/download`. Never request or automate these paths.
- **Allowed routes:** The same `robots.txt` explicitly permits automated access to HTML pages under LfU's public-data mandate (*"Suchmaschinen + KI-Bots: Zugang erlaubt (öffentlicher Datenauftrag)"*).
  - **Catalogue discovery:** Read the embedded `LfUMap.init({"pointer": [...]})` JSON arrays from `/de/fluesse/{abfluss,wasserstand,wassertemperatur}` (3 `GET`s covering all river gauges with `EPSG:4326` `lat`/`lon`, 8-digit station IDs, names, rivers, per-product `uri`, `dl`, and `v` flags).
  - **Offline catalogue enrichment:** During offline `generate_catalogue.py` builds, politely fetch each in-scope station's allowed *Stammdaten* HTML page (`/de/fluesse/{product}/{region}/{slug}-{id}`) and read-only `/download?wertart={tmw|ezw}` info page (without posting to `/de/downloadcenter/`) to populate native station metadata (drainage area and gauge-zero elevation projected into RivRetrieve's canonical `station_metadata` roles `drainage_area` and `elevation`), record spans, series-level annotations, and water-temperature download eligibility.
  - **Observation retrieval:** Use stateless `GET` requests to server-rendered HTML `<table class="tblsort">` routes (`.../jahreswerte/tabelle?beginn=DD.MM.YYYY&ende=DD.MM.YYYY` for daily tables; `.../messwerte/tabelle?beginn=DD.MM.YYYY&ende=DD.MM.YYYY` for sub-daily tables).
- **Parser precedent:** Use Python's stdlib `html.parser.HTMLParser` with strict structural validation — never regex for HTML tables, and no new third-party dependencies. This matches existing HTML-table observation parsing in `si_arso` (`src/rivretrieve/_internal/providers/si_arso/parse.py`) as well as HTML metadata/index parsing in `ch_foen` and `pl_imgw`.

### 2. Station eligibility and licensing boundary

- **Restrict v1 to download-enabled (`dl == "2"`) river stations.** GKD Bayern's `/de/impressum` licenses *"Download-Daten im GKD"* under **CC BY 4.0** (commercial use permitted, required attribution: `Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de`). Limiting the catalogue to `dl == "2"` stations excludes third-party hydropower, WSV, and other gauges where LfU disabled CSV downloads (`dl != "2"`).
- **Water-temperature eligibility:** Because `LfUMap.init` sets `dl=None` on `/de/fluesse/wassertemperatur`, verify download eligibility on each station's allowed `/download` page during Steps 1–2 and admit only download-enabled river temperature gauges.
- **Do not use LfU's INSPIRE Shapefile (`pegel_epsg4258_shp.zip`):** It is frozen at 2020-04-29, misses 175+ current gauges, carries outdated `DHHN12` datums, and is licensed `CC BY-SA 4.0` (ShareAlike).

### 3. Quantities, temporal resolutions, and statistics

Include **all available** river products and statistics across `discharge`, `stage`, and `temperature`:

- **Daily series (`jahreswerte/tabelle`):**
  - Quantities & native units: `discharge` (`m³/s` → `m3/s`), `stage` (`cm` → `m`, `vertical_reference="gauge_zero"`), and `temperature` (`°C` → `degC`).
  - Statistics: expose all three published daily columns — **`mean`, `max`, and `min`** — for all three quantities. All three arrive in a single 4-column HTML table per request and should share cached responses per station, quantity, and window.
  - Water-temperature header quirk: column 2 is titled `Wassertemperatur [°C]` (daily mean) rather than `Mittelwert [°C]`, alongside `Maximum [°C]` and `Minimum [°C]`.
  - Verify the exact source definition of daily `Maximum` and `Minimum` in Step 3 before assigning `temporal_support` (keep unknown if unestablished).
- **Sub-daily series (`messwerte/tabelle`):**
  - Include sub-daily `Einzelwerte` for `discharge`, `stage`, and `temperature`.
  - Because cadence varies across and even within stations (e.g., `15min` and `1h` mixed in a single series) and HTML tables omit a time-zone declaration, declare `frequency="unknown"`, `statistic="unknown"`, and `time_zone="unknown"` unless Step 3 establishes narrower, defensible facts across the network.
  - **Upstream DST behavior & bug:** GKD stores observations in fixed `MEZ` (`UTC+01:00`) but shifts HTML `/messwerte/tabelle` display timestamps into `Europe/Berlin` (`+1 h` in summer). Live probes in #876 also found a server-side double-DST bug on both spring-forward and autumn fall-back Sundays (returning 92 rows instead of 96, silently overwriting 4 15-minute readings twice a year). Do not silently fabricate missing readings or guess offsets; establish explicit handling in Step 4 if duplicate or non-monotonic local timestamps appear on transition days, and document both behaviors clearly in `docs/providers/de_bayern.md`.

### 4. Special stations, series annotations, and explicit exclusions

- **Virtual discharge gauges (`(virtuell)`):** Include download-enabled (`dl == "2"`) virtual discharge stations (computed total-river flow summing main channel and diversion canals, e.g., `16005703` *München (virtuell)*, which also appear in `CAMELS-DE`). Flag them via `AnnotationScope.SERIES` rather than dropping them.
- **Series-level annotations (`de_bayern.series`):** Define a standard `AnnotationSchema` with `AnnotationScope.SERIES` (following `at_ehyd.series`, `ar_ina.series`, and `fr_hydroportail.series`) exposing verified source attributes such as `is_virtual_gauge`, `operator` (verbatim `Betreiber`), and `gauge_zero_datum` (verbatim `Pegelnullpunktshöhe` string; also evaluate in Step 3 whether `PhysicalFacts.vertical_datum` should be populated alongside it, as in `de_pegelonline`). Because HTML `/tabelle` responses omit `Prüfstatus` (`Geprüft` vs `Rohdaten`), do **not** invent an observation-level quality annotation; document that validated historical and unchecked recent telemetry appear seamlessly together.
- **Cross-border river gauges:** Retain all `dl == "2"` river gauges published on `/de/fluesse/{abfluss,wasserstand,wassertemperatur}` (including border gauges on shared rivers in Hesse or Upper Austria) and document overlap with `at_ehyd` and `de_pegelonline`.
- **Explicit exclusions:**
  - The two `v="S"` flood-retention / lake-stage stations (`11606353` *Balzhausen HRB Becken* and `13134055` *Kissing / Auensee*), which are both `dl="0"` and carry a mislabelled `Wasserstand [cm]` table header while publishing values in `m ü. NHN`. Keep an explicit defensive exclusion of `v="S"` in the catalogue builder.
  - Non-river and non-continuous GKD themes: standing-water lakes (`/de/seen/*`), subsurface karst springs (`/de/grundwasser/quellschuettung`), suspended sediment (`/de/fluesse/schwebstoff`), irregular chemistry grab-sample temperature (`/de/fluesse/chemie`), and derived statistical summary tables (`.../statistik`).

## Key source pitfalls to preserve

- **Per-product URL slugs:** A single 8-digit station ID can have different `{region}/{slug}-{id}` paths across quantities (e.g., `10091008` uses `passau-10091008` for stage vs `passau-donau-10091008` for water temperature). Always store and use each product's own `LfUMap.init` `uri` rather than synthesizing slugs.
- **Missing sentinels and negative stage:** Preserve `--` as unmeasured/null (never coerce to `0.0`). Preserve valid negative stage values below *Pegelnullpunkt* (note that `CAMELS-DE` stripped values `< 0` when evaluating Step 6 comparisons).
- **Historical reach vs modern windows:** Test genuine retrieval near each sampled station's earliest-available date in Step 6, not only modern `CAMELS-DE` overlap windows.

## Externally observable evidence of success

A completed port (Steps 1–8) satisfies all requirements in [docs/maintenance/provider-ports.md](../../docs/maintenance/provider-ports.md):

1. Continuing research record and genuine retained source evidence (map JSON, *Stammdaten*, daily and sub-daily HTML responses across quantities, terms/robots recordings, and DST-transition witnesses) archived in the private `RivRetrieve/verification-evidence` repository.
2. Reproducible format-version-3 packaged catalogue (`generate_catalogue.py`, `origins.py`, Parquet/JSON artifacts) passing `tests/test_catalogue_origin_certification.py` and `tests/test_catalogue_lazy_pushdown.py`.
3. `de_bayern` registered in `BUILTIN_PROVIDER_IDS` with working `rr.find` / `rr.fetch` / `rr.series(..., annotations=True)` across daily (`mean`, `max`, `min`) and sub-daily (`unknown` frequency/statistic/time_zone) `discharge`, `stage`, and `temperature`.
4. Step 6 verification including a reproducible bounded `CAMELS-DE` comparison (`n > 0` overlapping non-null pairs per counted gauge, accounting for `CAMELS-DE`'s `< 0` stage filter) and historical-depth checks near earliest-available dates.
5. User documentation in `docs/providers/de_bayern.md` following the shared provider-page layout (including the exact `"What you can retrieve"` table header), attribution requirement, `de_bayern.series` annotations, absence of `Prüfstatus`, and sub-daily `MEZ`/`MESZ` + DST-transition caveats.
6. Final Step 8 manual review approved and `port/de-bayern` merged to `main`, with tracker [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) updated to `[x]`.

## Risks, uncertainties, and discretion left to implementation

- **Rechecking #876 leads:** Issue #876 is an exploratory research lead (2026-11-17); Steps 1–4 must independently re-verify live endpoints, `robots.txt`, `/de/impressum`, water-temperature `dl` coverage, empty-response shapes, and failure modes against fresh retained evidence.
- **Optional agency correspondence:** Sending a courtesy inquiry to `poststelle@lfu.bayern.de` (e.g., to report the HTML double-DST bug or request written confirmation of `/tabelle` CC BY 4.0 coverage) is optional and requires explicit maintainer authorization before sending.
- **Implementation discretion:** Window granularities (e.g., yearly for `jahreswerte/tabelle`, monthly for `messwerte/tabelle`), request pacing policy (shared transport pacing vs stricter courtesy pacing if needed), internal module layout, and test structure are left to the implementing agent.
