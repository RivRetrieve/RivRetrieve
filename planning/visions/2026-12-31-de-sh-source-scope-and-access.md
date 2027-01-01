# Germany (Schleswig-Holstein): LfU SH Pegel open data (`de_sh`) — source, scope and access

Establish Step 1 of the `de_sh` provider port: who measures and publishes
Schleswig-Holstein's state river hydrometric open data, which stations,
observation products, and metadata sources RivRetrieve will cover in v1, which
programmatic routes are permitted and reachable, and under what open-data
licence and attribution terms versus excluded website-`Impressum` routes. Later
Efforts build the station catalogue, series semantics, retrieval behavior,
provider integration, verification, and user documentation on this boundary.

Verified completion of the Step 1 work below completes
[#1774](https://github.com/RivRetrieve/RivRetrieve/issues/1774), Step 1 of
[Program #1301](https://github.com/RivRetrieve/RivRetrieve/issues/1301)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access),
[Use a dedicated port branch](../../docs/maintenance/provider-ports.md#use-a-dedicated-port-branch),
[Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine),
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/de-sh` as the base branch for all
PRs in Steps 1–7 (**never `main`**) and keep all port changes strictly out of
shared-engine code. Step 1 itself makes **no provider code or catalogue changes
in `RivRetrieve/RivRetrieve`**; its deliverables are the manifest-bound Step 1
originals and initial continuing private research record in
`RivRetrieve/verification-evidence`, keeping tracker `#870` current (marked
`- [ ] 🚧` when Step 1 execution starts), and the safe public handoff summary
on `#1774`. Exploratory notes in `#1301` (`2026-12-17`) and the `2026-12-31`
discovery probes are leads to substantiate against retained genuine responses,
not adopted authority on their own.

## Source, publisher, and access routes

- **Publisher and data collector:**
  - *Herausgeber* (publisher): **Landesamt für Umwelt des Landes
    Schleswig-Holstein (LfU)**, Hamburger Chaussee 25, 24220 Flintbek
    (`poststelle@lfu.landsh.de`), successor to *Landesamt für Landwirtschaft,
    Umwelt und ländliche Räume (LLUR)*.
  - *Datenerhebung* (data collection and station operation): **Landesbetrieb für
    Küstenschutz, Nationalpark und Meeresschutz Schleswig-Holstein (LKN.SH)**
    (regional offices in Kiel, Husum, Itzehoe, and Flintbek).
  - **Zero WSV federal overlap in Open Data:** Although `hsi-sh.de/impressum.html`
    notes that federal WSV (*Wasserstraßen- und Schifffahrtsverwaltung des
    Bundes*) data is displayed on the `hsi-sh.de` portal via web service, all
    `620` stations (`841` surface-water `Pegel` packages) in LfU's Open Data
    CKAN catalogue are LKN.SH state gauges (`110*`, `111*`, `112*`, `114*`),
    with zero WSV federal gauges in CKAN.
- **Provider identity and working access kind:** `provider_id` is `de_sh` with
  `countries = ("DE",)`. Adopt anonymous `LiveStages`
  (`required_credentials = ()`, `optional_credentials = ()`) over HTTPS `GET`,
  confirming access behavior against retained genuine originals.
- **`robots.txt` and request pacing (probed `2026-12-31`; retain and verify in
  Step 1):**
  - **Runtime observation host (`https://hsi-sh.de`):**
    `https://hsi-sh.de/robots.txt` returned `HTTP 404` and no publisher-stated
    numeric rate limit was found. Runtime observation downloads hit only
    `hsi-sh.de` (`https://hsi-sh.de/pegel/download/{mstnr}_{q,w}_messwerte.csv`).
    Use RivRetrieve's conservative shared default (`DEFAULT_SERVICE_POLICY`:
    `1.0 s` minimum interval, serial `max_in_flight = 1`) as the working
    baseline for `service_policies` in Step 5 unless Step 4 observes throttling
    or stricter published guidance (using a conservative `>= 1.2 s` margin
    during Step 1 capture).
  - **Offline metadata/catalogue host (`https://opendata.schleswig-holstein.de`):**
    `https://opendata.schleswig-holstein.de/robots.txt` returned `HTTP 200`
    declaring **`Crawl-delay: 10`** (and `Disallow` on `/dataset/rate/`,
    `/revision/`, and `/dataset/*/history`). Every Step 1 capture and offline
    catalogue script hitting `opendata.schleswig-holstein.de` must honor
    `>= 10 s` between requests to that host. A single CKAN query —
    `GET https://opendata.schleswig-holstein.de/api/3/action/package_search?fq=organization:lfu+AND+tags:Pegel&rows=1000`
    — retrieves all `842` matching packages (`841` station-product datasets plus
    `hydrologisches-pegel-messnetz`) in one call.
  - **Companion WFS (`https://umweltgeodienste.schleswig-holstein.de/WFS_UWAT`):**
    Both `robots.txt` and `GetCapabilities` timed out during the `2026-12-31`
    probe. Run one dated bounded reachability check on
    `WFS_UWAT?SERVICE=WFS&REQUEST=GetCapabilities` during Step 1 and record its
    outcome (timeout/status) in `research/de-sh-source-access.md` so unavailable
    access is distinguished from uncollected evidence. WFS is not required for
    Step 1 because all `620/620` CKAN stations natively carry WGS84 coordinates
    in `extras.spatial`; any further WFS evaluation is deferred to Step 2 if
    reachable.

## Settled v1 scope (observations, stations, and metadata)

Working descriptions below ("daily mean", units, status codes) reflect LfU SH's
CKAN descriptions, official Frictionless schemas, and `2026-12-31` probes;
formal `PhysicalFacts`, vertical datum semantics, timezone rules, and
`AnnotationSchema` declarations belong to Step 3 (`#1775`).

### Observation routes and products (strictly `CC BY 4.0` Open Data CSVs)

- **Discharge (`Abfluss`):**
  `https://hsi-sh.de/pegel/download/{mstnr}_q_messwerte.csv` (`221` CKAN
  packages; Frictionless descriptor
  `https://hsi-sh.de/pegel/od/{mstnr}_q_messwerte.json` referencing official
  schema `https://opendata.schleswig-holstein.de/schema/pegel-abfluss.json`).
  Semicolon-delimited ISO-8859-1 CSV (`Zeit;abfluss;abfluss_status;valueType`;
  `m³/s`, `"null"` missing sentinel, status `0` = *nicht qualitätsgesichert* /
  `1` = *qualitätsgesichert*, history from `1984-11-02`). CKAN
  `extras.temporal_end` summaries across `in Betrieb` discharge packages show
  typical rating-curve validation lag (`9` reaching `2026`, `48` ending `2025`,
  `64` ending `2024` as of `2026-12-31`, spot-checked against sample CSVs
  `114069` and `114200`); verify from the single retained CKAN `package_search`
  JSON and retained sample CSVs (do not crawl all individual CSVs in Step 1) and
  record for Steps 3 and 7.
- **Stage (`Wasserstand`):**
  `https://hsi-sh.de/pegel/download/{mstnr}_w_messwerte.csv` (`620` CKAN
  packages covering all `620` stations, `0` Q-only stations; descriptor
  `https://hsi-sh.de/pegel/od/{mstnr}_w_messwerte.json` referencing
  `https://opendata.schleswig-holstein.de/schema/pegel-wasserstand.json`).
  Semicolon-delimited ISO-8859-1 CSV
  (`Zeit[MEZ];wasserstand;wasserstand_status;valueType`; `cm`, `"null"` missing
  sentinel, status `0`/`1`, history from `1984-11-01`; `305/355` `in Betrieb`
  stage packages had CKAN `extras.temporal_end` in `2026` as of `2026-12-31`).

### Station scope (inland stations, active and retired)

- **Included:** Inland rivers, canals, coastal-dike drainage (`Binnenpegel`),
  and the two lake-outlet gauges that publish discharge (`114397` *Krems 2* /
  *Börnsee* and `114535` *Efkebüll BP* / *Geltinger See*) — provisionally
  estimated at `~391` stations (including all `221` discharge stations) from the
  `2026-12-31` exploratory probes.
- **Active and retired gauges:** Include **both** active (`in Betrieb`) and
  retired (`stillgelegt`) gauges (`76` retired discharge packages plus
  historical stage packages) so multi-decade historical records remain
  retrievable.
- **Open-data-only classification constraint for Step 2:** Exact deterministic
  station filtering (and final per-category station counts) belongs to Step 2
  (`#1770`) and **must rely strictly on openly licensed inputs** (`CC BY 4.0`
  CKAN tags/titles/spatial, `dl-by-de/2.0` `llur` `pegel.csv`, `CC BY 4.0` CSV
  `valueType` checks, and `CC BY 4.0` `WFS_UWAT` if reachable) — never on
  Impressum-bound `hsi-sh.de/pegel/stamm_csv/*` files.

### Station-metadata sources (openly licensed only)

- **Primary (`CC BY 4.0`):** CKAN
  `package_search?fq=organization:lfu+AND+tags:Pegel&rows=1000` (`620/620`
  stations with native WGS84 GeoJSON `Point` coordinates in `extras.spatial`,
  water-body and `in Betrieb`/`stillgelegt` tags, `temporal_start`/`temporal_end`,
  LKN `contact_name`, and verbatim DCAT-AP.de licence/attribution metadata).
- **Verified open supplement (`dl-by-de/2.0`):** Predecessor `llur` Open Data
  dataset `pegel-stammdaten` (`pegel.csv` and `pegel-stammdaten.json` on
  `opendata.schleswig-holstein.de`, frozen `2020-01-22`, matching `547/620`
  CKAN stations) supplying `einzugsgebiet` (drainage area in km²), `pnp`,
  `pnp_gueltig_ab`, `gewaesser`, and `gewaesserfolge` for matched gauges.

### Overlap positioning

- `de_sh` provides LfU SH / LKN.SH's full state river network (provisionally
  `~391` inland stations, `221` with discharge, `1984–present`), complementing
  `de_niwis` ([#1375](https://github.com/RivRetrieve/RivRetrieve/issues/1375),
  `7` curated `DESH` stations from `1991–present`) and `de_pegelonline` (WSV
  federal waterways; `0` WSV stations in `de_sh` CKAN).

## Explicit exclusions and licence boundary

- **Portal-only `hsi-sh.de` resources under restrictive `Impressum`:**
  `https://hsi-sh.de/impressum.html` explicitly prohibits commercial reuse and
  modification (*"Es ist nicht gestattet, diese Veröffentlichung oder Teile
  daraus zu kommerziellen Zwecken zu nutzen sowie die Daten in irgendeiner
  Weise zu verändern."*). All unlisted `hsi-sh.de` endpoints that are **not**
  published as `CC BY 4.0` distributions in CKAN are excluded from v1 — including
  the portal's rolling 7-day sub-daily `hsidata/`, rolling current-year
  `hsidatajahr/`, and `stamm_csv/` (`pegel_stammdaten.csv`,
  `pegel_hw_binnen.csv`, `pegel_hw_tide.csv`) files. Do not archive restricted
  portal-only code or data tables in `verification-evidence`; retain
  `impressum.html` as the legal exclusion witness and document the excluded
  route families in `research/de-sh-source-access.md`.
- **Open-coast marine gauges (provisional exploratory estimate `~109` stations,
  `0` Q):** Excluded upfront as outside RivRetrieve's inland river scope
  (`Nordsee`, `Salzwasserbiotop Beltringharde`, Hallig island gauges; probed
  `110007` *Schlüttsiel AP* publishes semi-diurnal `thw`/`tlw` tidal extremes
  only, zero `mw`).
- **Estuarine `thw`/`tlw`-only tidal river-mouth gauges (provisional exploratory
  estimate `~8` stations, `0` Q):** Excluded from v1 (gauges on Stör, Pinnau,
  Krückau, Elbe, and Wedeler Au whose probed CSVs — e.g. `110022` *Kasenort*
  and `114546` *Heiligenstedten* — contain only irregular semi-diurnal
  `thw`/`tlw` tidal extremes and zero daily `mw` rows; exact full-catalogue
  membership is finalized in Step 2 from openly licensed inputs).
- **Stage-only inland lakes/ponds (provisional exploratory estimate `~112`
  W-only stations):** Excluded from v1 as non-river water bodies (while
  retaining the two lake-outlet gauges that measure river discharge, `114397`
  and `114535`).
- **Groundwater (`~790` `Grundwasserstand` packages, including `30`
  `Online-Messstation` wells):** Outside RivRetrieve's river scope; excluded
  cleanly via `tags:Pegel`.
- **River water temperature:** Not published by LfU SH (CKAN `"Wassertemperatur"`
  returns only a marine MSRL WMS layer and an MJG bathing-water dataset).
- **External agency correspondence:** Not required for v1. Do not contact LfU SH
  (`poststelle@lfu.landsh.de`) or LKN.SH without explicit maintainer
  authorization.

## Terms, licence, and attribution evidence

Retain raw source recordings in `RivRetrieve/verification-evidence` so Step 2
(`#1770`) and Step 6 (`#1773`) satisfy automatic `verified_public_recording`
`exact_text` parity in original German (never translated or paraphrased):

- **Observation CSVs and primary CKAN catalogue (`CC BY 4.0`):** Retained CKAN
  JSON (`package_search` / `package_show`) provides both structured fields
  (`license_id`, `license_title`, `notes` containing the verbatim German
  raw-data/liability disclaimer, and `extras.licenseAttributionByText: "LfU-SH"`)
  and embedded `extras.original_rdf` DCAT-AP.de Turtle statements, paired with
  the official Frictionless schemas `pegel-abfluss.json` and
  `pegel-wasserstand.json`.
- **Optional `llur` metadata supplement (`dl-by-de/2.0`):** Retained CKAN
  `package_show?id=pegel-stammdaten` JSON (extracting and verifying its verbatim
  `dl-by-de/2.0` licence, attribution, and terms text), plus
  `pegel-stammdaten.json` and `pegel.csv`.
- **Exclusion boundary witness:** Raw `https://hsi-sh.de/impressum.html`
  recording substantiating the non-commercial / no-modification restriction on
  unlisted `hsi-sh.de` portal files.

## Deferred to later Efforts

- **Step 2 ([#1770](https://github.com/RivRetrieve/RivRetrieve/issues/1770)):**
  Open-data-only deterministic filtering of marine / `thw`/`tlw`-only / W-only
  lake stations, `WFS_UWAT` reachability recheck (`pyproj>=3.8.0` and
  `PyprojCrsConversion` are already on `main` if projected `EPSG:25832`
  coordinates from `WFS_UWAT` are ever adopted), `CatalogueBuildPlugin`
  (`catalogue_build.py` / `generate_catalogue.py` / `origins.py`), curated
  `StationMetadataField` declarations + `declarations/de_sh/station_metadata.json`,
  and dual-licence (`CC BY 4.0` + `dl-by-de/2.0` supplement) `provider.json`
  provenance.
- **Step 3 ([#1775](https://github.com/RivRetrieve/RivRetrieve/issues/1775)):**
  Formal `SourceIdentity` / `PhysicalFacts`, stage datum (`cm` above `PNP`,
  checking high-value gauges such as `114396` and `NHN`/`NN` status), `Zeit`
  vs. `Zeit[MEZ]` timezone/day-definition verification across representative
  gauges, `"null"` missing-value masking, `valueType` (`mw` vs. any `ew`/`thw`/`tlw`
  rows), and `AnnotationSchema` for `abfluss_status` / `wasserstand_status`.
- **Step 4 ([#1776](https://github.com/RivRetrieve/RivRetrieve/issues/1776)):**
  `SourceRequestPlanner` unwindowed CSV fetch/clip/cache/error contract and
  `PublisherServicePolicy`.
- **Steps 5–8 ([#1769](https://github.com/RivRetrieve/RivRetrieve/issues/1769),
  [#1773](https://github.com/RivRetrieve/RivRetrieve/issues/1773),
  [#1772](https://github.com/RivRetrieve/RivRetrieve/issues/1772),
  [#1780](https://github.com/RivRetrieve/RivRetrieve/issues/1780)):**
  Lazy `ProviderPlugin` integration strictly inside `de_sh`, stratified
  verification (including bounded independent comparison such as `CAMELS-DE` /
  `E-STREAMS` with `n > 0` overlapping non-null pairs per counted gauge plus an
  earliest-available-record probe), user documentation (`docs/providers/de_sh.md`),
  and Step 8 manual review by `@thiagovmdon` before merging `port/de-sh` into
  `main` and ticking `#870`.

## Evidence, verification, and handoff

No `de_sh` record exists yet in the private
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
repository. Follow `verification-evidence`'s own branch and archive-intake
conventions during Step 1:

1. **Mark Step 1 in progress on tracker `#870` when execution starts:** Fetch
   the latest body of [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
   immediately before editing and change only `de_sh`'s line from `- [ ]` to
   `- [ ] 🚧`, appending a short status note naming `port/de-sh`, `#1301`, and
   `#1774` per
   [provider-ports.md](../../docs/maintenance/provider-ports.md#keep-the-provider-ports-tracker-current).
2. **Acquire and archive genuine Step 1 originals:** Capture, publish, and
   register manifest-bound originals with receipts in
   `RivRetrieve/verification-evidence` (following the archive README's
   validation and independent byte-parity fetch checks), honoring `>= 10 s`
   pacing on `opendata.schleswig-holstein.de` and `>= 1.2 s` on `hsi-sh.de`,
   covering:
   - `https://opendata.schleswig-holstein.de/robots.txt` (`HTTP 200`,
     `Crawl-delay: 10`) and `https://hsi-sh.de/robots.txt` (`HTTP 404`,
     preserving status/headers per archive conventions and logging the dated
     check in `research/de-sh-source-access.md`);
   - `https://hsi-sh.de/impressum.html` (terms/exclusion witness) and CKAN
     `package_show` records for `hydrologisches-pegel-messnetz` (`CC BY 4.0`)
     and `pegel-stammdaten` (`dl-by-de/2.0`);
   - full `GET https://opendata.schleswig-holstein.de/api/3/action/package_search?fq=organization:lfu+AND+tags:Pegel&rows=1000`
     JSON substantiating package/station counts, uniform `CC BY 4.0` licensing,
     `licenseAttributionByText: "LfU-SH"`, `620/620` WGS84 `extras.spatial`
     coordinates, CKAN `extras.temporal_end` lag summaries, and zero WSV federal
     gauges;
   - official Frictionless schemas
     `https://opendata.schleswig-holstein.de/schema/pegel-abfluss.json` and
     `https://opendata.schleswig-holstein.de/schema/pegel-wasserstand.json`,
     plus `llur` `pegel-stammdaten.json` and `pegel.csv`;
   - representative genuine `CC BY 4.0` CSV + Frictionless descriptor pairs:
     - an active 2026 Q+W inland river gauge (e.g. `114069` *Treia* / *Treene*),
     - an active Q-lagging + 2026-W inland river gauge (e.g. `114200`
       *Padenstedt* / *Stör*),
     - a retired (`stillgelegt`) Q+W historical gauge (e.g. `114396` *Westerrade
       - Struckau*),
     - one lake-outlet Q gauge (e.g. `114397` *Krems 2* / *Börnsee* or `114535`
       *Efkebüll BP* / *Geltinger See*);
   - boundary exclusion witnesses:
     - one open-coast `thw`/`tlw` CSV (e.g. `110007` *Schlüttsiel AP*),
     - one estuarine `thw`/`tlw` CSV (e.g. `110022` *Kasenort* or `114546`
       *Heiligenstedten*),
     - one stage-only inland lake CSV/package (e.g. `114055` *Postsee* or
       `114470` *Krummsee*),
     - CKAN `fq=organization:lfu+AND+tags:Grundwasserstand&rows=5` (substantiating
       the `~790` groundwater count) and `tags:"Online-Messstation"` sample
       (`30` groundwater wells),
     - CKAN `"Wassertemperatur"` search (`0` river temperature);
   - one dated bounded reachability check on
     `https://umweltgeodienste.schleswig-holstein.de/WFS_UWAT?SERVICE=WFS&REQUEST=GetCapabilities`
     (logged in `research/de-sh-source-access.md` if it times out, or captured
     if reachable).
   - If live CKAN counts drift slightly on capture day under the same `CC BY 4.0`
     / `dl-by-de/2.0` terms, record the actual retained counts and note the
     delta against the `2026-12-31` probe; pause and escalate to the maintainer
     only on a material contradiction (such as a newly restrictive licence or a
     blocked open-data route).
3. **Create the single continuing private research record:** Author
   `research/de-sh-source-access.md` in `RivRetrieve/verification-evidence`,
   strictly scoped to Step 1 (verified publisher and access facts, `robots.txt`
   and pacing, settled scope and exclusions including observed portal-only
   `hsi-sh.de` route families, verbatim German licence, attribution, and
   `Impressum` excerpts for both `CC BY 4.0` and `dl-by-de/2.0`, dated live
   checks including `WFS_UWAT`, reconciliation against `#1301`, and material
   unknowns with downstream impacts). Later Efforts extend this same file rather
   than creating parallel records.
4. **Public handoff:** Once the retained Step 1 originals are published and
   merged alongside `research/de-sh-source-access.md` in
   `RivRetrieve/verification-evidence`, post a concise, safe public handoff
   summary on [#1774](https://github.com/RivRetrieve/RivRetrieve/issues/1774)
   (keeping private originals out of public issues and this repository), leave
   `#870` at `- [ ] 🚧` (not ticked until Step 8 merges into `main`), and mark
   `#1774` complete (closed) once the `verification-evidence` PR is merged.

Step 1 is complete when the manifest-bound Step 1 originals and continuing
private research record in `RivRetrieve/verification-evidence` substantiate the
source, access, terms, CKAN-level totals, and representative category-witness
claims above (with provisional station-partition estimates handed off cleanly
to Step 2), `#870` is current, and the safe public handoff summary is posted on
`#1774`. Stop at the Step 1 handoff; do not begin Steps 2–7.
