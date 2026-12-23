# Sweden: SMHI Hydrological Observations (`se_smhi`) — source, scope and access

Establish Step 1 of the `se_smhi` provider port: who measures and publishes
Sweden's SMHI Hydrological Observations (*Hydrologiska observationer*) river
hydrometric data, which parameters, feeds, and station subsets RivRetrieve will
cover in v1, which programmatic routes and formats are reachable, and under what
licence, attribution, and fair-use terms. Later Efforts build the station
catalogue, series semantics, retrieval behavior, provider integration,
verification, and user documentation on this boundary.

Verified completion of the Step 1 work below completes
[#1484](https://github.com/RivRetrieve/RivRetrieve/issues/1484), Step 1 of
[Program #359](https://github.com/RivRetrieve/RivRetrieve/issues/359) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access)
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/se-smhi` as the base branch for all
PRs in Steps 1–7 (**never `main`**). `port/se-smhi` already exists on GitHub
(branched from `main`); reuse it. Step 1 itself makes **no provider code,
packaged catalogue, or user documentation changes in `RivRetrieve/RivRetrieve`**;
its deliverables are the verified Step 1 originals and initial continuing
private research record in `RivRetrieve/verification-evidence`, keeping tracker
`#870` current (marked `- [ ] 🚧` when Step 1 execution starts), recording the
Program-level scope findings on `#359`, and posting the safe public handoff
summary on `#1484`. Exploratory notes in `#359` (legacy PR #111, `hydrodownloadR`
`SE_SMHI`, and the `2026-09-23` live notes) are leads to re-verify against
retained genuine responses, not adopted authority.

## Source and access

- **Publisher and network:** Swedish Meteorological and Hydrological Institute
  (**SMHI**, *Sveriges meteorologiska och hydrologiska institut*,
  `hydrolog@smhi.se` / `dataleveranser@smhi.se`), publishing Sweden's national
  hydrological observations across both SMHI's own network (`SMHIs stationsnät`,
  `CORE`) and third-party agreement stations (`Övriga stationer`, `ADDITIONAL`).
- **Provider identity and working access kind:** `provider_id` is `se_smhi`.
  Adopt anonymous `LiveStages` (`required_credentials=()`,
  `optional_credentials=()`) over HTTPS `GET` against
  `https://opendata-download-hydroobs.smhi.se/api/version/1.0/...` (pinned to
  `1.0` rather than mutable `latest`, which currently aliases `1.0`). Confirm
  access behavior against retained genuine originals.
- **Request pacing and published limits:** Neither SMHI's terms of use
  (`https://www.smhi.se/data/om-smhis-data/villkor-for-anvandning`) nor its data
  policy (`https://www.smhi.se/data/om-smhis-data/smhis-datapolicy`) publishes a
  numeric request rate limit — only fair-use and caching guidance (*"Lasta inte
  ner SMHIs tjänster i onödan... Undvik även att hämta samma data fler gånger...
  Utnyttja möjligheten till tidsbegränsad cachning av data enligt våra metadata
  och eventuella klient-cache-direktiv"*). `corrected-archive/data.csv` sends
  `Cache-Control: max-age=84765` and supports `Accept-Encoding: gzip` (e.g.,
  `291 KB` raw → `64 KB` gzipped for 42 years of daily discharge at station
  `2357`). Use polite serial pacing (`>= 1.2 s` minimum interval,
  `User-Agent: RivRetrieve`) for Step 1 archive captures and RivRetrieve's
  conservative `DEFAULT_SERVICE_POLICY` (`1.0 s` minimum interval, serial
  `max_in_flight=1`) as the working baseline for Step 5 unless Step 4 observes
  throttling or stricter published guidance.
- **Route access, format break vs. `#359`, and `robots.txt` (probed `2026-12-21`;
  retain and verify in Step 1):**
  - `https://opendata-download-hydroobs.smhi.se/robots.txt` returned `HTTP 404`
    (Varnish; no crawler restrictions published).
  - Discovery endpoints: `GET /api.json`, `GET /api/version/1.0.json`,
    `GET /api/version/latest.json`,
    `GET /api/version/1.0/parameter/{id}.json`,
    `GET /api/version/1.0/parameter/{id}/station/{station}.json`, and
    `GET /api/version/1.0/parameter/{id}/station/{station}/period/{period}.json`.
  - **Material upstream format change (`corrected-archive` is CSV-only):**
    Requesting `period/corrected-archive/data.json` returned **`HTTP 406 Not
    Acceptable`** (Varnish) across all tested parameters (`1`, `2`, `4`),
    superseding legacy PR #111, `hydrodownloadR` `SE_SMHI`, and `#359`'s
    `2026-09-23` notes. Every `period/corrected-archive.json` descriptor
    advertises **only `text/plain` (`data.csv`)** — UTF-8 with BOM,
    semicolon-delimited (`;`), carrying station/parameter headers, observations,
    quality codes (`G`, `Y`, `O`), and inline Swedish documentation notes.
  - Rolling feeds (`latest-day`, `latest-hour`) continue to advertise
    `data.json`, `data.xml`, and `data.csv`.
  - Error shapes observed on `2026-12-21`: invalid parameter
    (`parameter/999.json`) returned `HTTP 404` (Apache Tomcat); invalid station
    on `corrected-archive/data.json` returned `HTTP 406` (Varnish). Check and
    retain an invalid-station witness on `data.csv` and `station/{id}.json` as
    well so Step 4 has a clear error baseline.
  - Authoritative plain-HTTPS metadata and terms pages (no JavaScript wall):
    - `https://www.smhi.se/data/om-smhis-data/villkor-for-anvandning`
      (updated `2026-06-15`, plain HTML),
    - `https://www.smhi.se/data/om-smhis-data/smhis-datapolicy` (plain HTML),
    - Linked INSPIRE/ISO 19139 XML records at
      `https://opendata-catalog.smhi.se/md/<uuid>` (no `.xml` suffix; linked via
      `rel="iso19139"` in `latest-day` / `latest-hour` `data.json` responses):
      service record `ae7f2051-7693-4cc6-8528-de1b6a592cef`, daily discharge
      `ba15aad9-1b42-4224-bec7-428e592bed14`, 15-min discharge
      `545f7280-7d15-11ed-a51b-432755aaeed3`, and excluded lake stage
      `2ef48b70-7d1f-11ed-a51b-432755aaeed3` (plus equivalent catalog records for
      parameters `10` and `4` if discoverable).
    - Note: `https://opendata.smhi.se/hydroobs/resources/data` is a Docusaurus
      SPA shell whose static HTML omits rendered body text; treat the direct
      `smhi.se` HTML pages, ISO 19139 XMLs, and inline CSV metadata headers as
      the primary verbatim public recordings.

## Settled v1 scope and explicit exclusions

Working parameter descriptions below reflect SMHI's API metadata and live
probes; formal `SourceIdentity`, `PhysicalFacts`, daily/monthly aggregation
proof, Swedish-summer-time/UTC temporal support, and `G`/`Y`/`O`
`AnnotationSchema` definitions belong to Step 3 (`#1486`).

### In-scope parameters, feeds, and station subsets (v1)

- **Parameter `1` — `Vattenföring (Dygn)` (daily discharge, `m³/s`):** `697`
  stations (`297` active, `1851-01-01`–`2026-12-21` as probed `2026-12-21`;
  updated from `720` in `#359`). Pair `corrected-archive/data.csv` with rolling
  `latest-day` (`data.csv` / `data.json`).
- **Parameter `2` — `Vattenföring (15 min)` (15-minute discharge, `m³/s`):**
  `458` stations (`265` active, `1951-01-01`–`2026-12-21`; `5` stations not in
  parameter `1`; updated from `720` in `#359`). Pair
  `corrected-archive/data.csv` with rolling `latest-day` and `latest-hour`.
  (`corrected-archive` ignores `from`/`to` and returns full station history;
  Step 4 will settle gzip/streaming, caching, and overlap deduplication.)
- **Parameter `10` — `Vattenföring (Månad)` (monthly discharge, `m³/s`):** `681`
  stations (`281` active, `1851-11-30`–`2026-11-30`; `100%` subset of
  parameter `1`). `corrected-archive/data.csv` only.
- **Parameter `4` — `Vattendragstemperatur` (historical river water temperature,
  `°C`):** `176` stations (`0` active, `1946-03-31`–`2003-05-04`; `0` overlap
  with parameter `1`; all `owner="-"`, all `measuringStations="ADDITIONAL"`).
  `corrected-archive/data.csv` only. Retained as a low-cost historical Swedish
  river water-temperature archive; Step 3 verifies quality codes and semantics,
  and Step 7 documents its historical-only (`<= 2003`) third-party status.
- **Station networks included:** Include **all stations** (`CORE` and
  `ADDITIONAL`, across all `owner` values: `SMHI`, `Extern`, `Extern/SMHI`, `-`)
  within the four in-scope parameters, preserving `owner` and
  `measuringStations` in Step 2 station metadata so users can inspect or filter
  them transparently.

### Explicit exclusions (v1; retain boundary witnesses in Step 1)

- **Parameter `3` — `Vattenstånd` (`10` stations, `cm`):** Excluded from v1 as
  **lake-only** (outside RivRetrieve's river scope). SMHI's official INSPIRE/ISO
  19139 metadata (`2ef48b70-7d1f-11ed-a51b-432755aaeed3`) explicitly states:
  *"Daglig uppgift om vattenstånd i några stora sjöar i Sverige. Dygnsvärdena
  uppmäts oftast kl. 08.00 (svensk sommartid)."* All 10 stations monitor large
  Swedish lakes (e.g., Vänern, Vättern/Motala, Mälaren, Hjälmaren, Storsjön,
  Siljan/Byrviksbanken, Ringsjön, Vombsjön, Båven/Sibro, Fågeludden). Retain
  `parameter/3.json` and the ISO 19139 XML as boundary witnesses.
- **Parameters `5`–`9` (`Isläggning`, `Islossning`, `Istjocklek`,
  `Snödensitet`, `Vatteninnehåll`):** Excluded upfront at Program level as
  cryosphere/snow/ice parameters outside river hydrometry scope.
- **`corrected-archive/data.json`:** Upstream returns `HTTP 406 Not Acceptable`
  (Varnish); retain a `406` boundary witness explaining why `se_smhi` reads
  `corrected-archive/data.csv`.
- **`parameter/2/station-set/all` (`latest-hour` snapshot across all active
  stations):** Retain the descriptor as a boundary witness; not a primary
  per-station historical retrieval route.

## Terms, licence, attribution, and correspondence

- **Open licence (`CC BY 4.0 SE`):** `villkor-for-anvandning` (updated
  `2026-06-15`) explicitly publishes SMHI's open data under **Creative Commons
  Erkännande 4.0 SE**, permitting copying, distribution, derivatives, and
  commercial reuse with attribution to **SMHI** and indication of changes.
  `smhis-datapolicy` confirms free downloads from `smhi.se` and open-data
  services, and the INSPIRE ISO 19139 records confirm `"No limitations to public
  access"` while linking `villkor-for-anvandning`.
- **Verbatim recording rule:** Check every Swedish `exact_text` excerpt recorded
  for later Step 2 `SourceStatement` (`verified_public_recording`) parity
  byte-for-byte against the retained `.body` files (exact Swedish bytes/HTML
  entities, never translated or paraphrased).
- **No external correspondence:** Licence, attribution, free access, `EPSG:4326`
  coordinate reference system, and parameter boundaries are already published
  verbatim over plain HTTPS. Do not send external correspondence to SMHI during
  Step 1.

## Material unknowns deferred to downstream Efforts

- **Step 2 ([#1485](https://github.com/RivRetrieve/RivRetrieve/issues/1485)):**
  Full station-ID and `EPSG:4326` coordinate reconciliation across `{1, 2, 10,
  4}`, descriptive metadata mapping (`catchmentName`, `catchmentNumber`,
  `catchmentSize`, `region`, `owner`, `measuringStations`), station-product
  availability verification without over-promising coverage, and v4 catalogue
  publication.
- **Step 3 ([#1486](https://github.com/RivRetrieve/RivRetrieve/issues/1486)):**
  Formal `SourceIdentity` and `PhysicalFacts`, verifying documented aggregation
  statistics for daily (`1`), 15-min (`2`), monthly (`10`), and water
  temperature (`4`) (do not infer "mean" from field names alone), exact temporal
  support for Swedish-summer-time daily timestamps (`22:00` UTC start) and UTC
  15-min timestamps, quality-code distributions across `4`, and declared
  `AnnotationSchema` definitions for `G`, `Y`, `O`.
- **Step 4 ([#1487](https://github.com/RivRetrieve/RivRetrieve/issues/1487)):**
  Unwindowed `corrected-archive/data.csv` handling (gzip, memory/streaming
  behavior for multi-decade parameter `2` stations), pairing/deduplication and
  revision boundaries with `latest-day` / `latest-hour`, empty vs. invalid
  station/parameter error semantics (`404` / `406`), and live pacing checks.
- **Steps 5–8 ([#1488](https://github.com/RivRetrieve/RivRetrieve/issues/1488)–[#1491](https://github.com/RivRetrieve/RivRetrieve/issues/1491)):**
  Provider integration on `port/se-smhi`, verification against retained genuine
  evidence and a bounded observational comparison (evaluating `CAMELS-SE`,
  `E-STREAMS`, or `Caravan`/GRDC), user documentation
  (`docs/providers/se_smhi.md`), and Step 8 manual review by `@thiagovmdon`
  after `main` alignment and affected Step 6 reruns before merging
  `port/se-smhi` into `main` and ticking `#870`.

## Evidence, verification, and handoff

No `se_smhi` record exists yet in the private
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
repository. Follow `verification-evidence`'s own branch and archive-intake
conventions during Step 1:

1. **Mark Step 1 in progress on tracker `#870` when execution starts:** Fetch the
   latest body of [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
   immediately before editing and change only `se_smhi`'s line from `- [ ]` to
   `- [ ] 🚧`, appending a short status note naming `port/se-smhi` and `#1484`
   per [provider-ports.md](../../docs/maintenance/provider-ports.md#keep-the-provider-ports-tracker-current).
2. **Acquire and archive genuine Step 1 originals:** Capture politely
   (anonymous, `User-Agent: RivRetrieve`, serial, `>= 1.2 s` minimum interval),
   publish, and register manifest-bound originals with receipts in
   `RivRetrieve/verification-evidence` (validated via `python -B -m archive
   validate` and an independent `python -B -m archive fetch` byte-parity check
   per the archive README) covering:
   - `robots.txt` (`HTTP 404`), `api.json`, `version/1.0.json`, and
     `version/latest.json`;
   - verbatim terms and metadata recordings: `villkor-for-anvandning`,
     `smhis-datapolicy`, and the linked INSPIRE/ISO 19139 XML records
     (`ae7f2051-...`, `ba15aad9-...`, `545f7280-...`, `2ef48b70-...`, plus
     equivalent records for parameters `10` and `4` if discoverable);
   - full `parameter/{1,2,10,4}.json` station listings substantiating live
     in-scope station counts and network splits (`CORE`/`ADDITIONAL`, `owner`),
     plus `parameter/3.json` as the excluded lake-stage witness;
   - representative station and period descriptors across `{1, 2, 10, 4}`:
     `period/corrected-archive.json` across all four parameters (showing
     `corrected-archive` advertises `data.csv` only), plus
     `period/latest-day.json` (for `1` and `2`) and `period/latest-hour.json`
     (for `2`) substantiating rolling-feed format advertisement;
   - small genuine observation samples across all four in-scope parameters:
     `corrected-archive/data.csv` for `{1, 2, 10, 4}`, plus `latest-day`
     (`data.json` and `data.csv`) for `1` and `latest-day` / `latest-hour`
     (`data.json` and `data.csv`) for `2`, selecting a short-record station for
     parameter `2`'s `corrected-archive/data.csv` sample (or `latest-day` /
     `latest-hour` plus a bounded/short-history archive witness) so Step 1
     avoids downloading unnecessarily huge multi-decade 15-min files;
   - boundary and error witnesses: `corrected-archive/data.json` returning
     `HTTP 406`, `parameter/2/station-set/all.json`, invalid parameter
     (`HTTP 404`), and invalid station (`station/{id}.json` and
     `corrected-archive/data.csv`).
   - If live station counts drift slightly on capture day under the same open
     `CC BY 4.0 SE` terms, record the actual retained counts and note the delta
     against `2026-12-21`; pause and escalate to the maintainer only on a
     material contradiction (such as restrictive terms or blocked CSV access).
3. **Create the single continuing private research record:** Author
   `research/se-smhi-source-access.md` in `RivRetrieve/verification-evidence`,
   strictly scoped to Step 1 (verified publisher/access facts, `robots.txt`,
   settled scope and exclusions, verbatim Swedish licence/attribution excerpts
   verified byte-exact against retained `.body` files, dated live checks,
   confirmations/corrections against `#359`, and material unknowns carried
   forward). Later Efforts extend this same file rather than creating parallel
   records.
4. **Public handoff:** Once the retained Step 1 originals and
   `research/se-smhi-source-access.md` are published and merged in
   `RivRetrieve/verification-evidence` and substantiate every claim above:
   - append a concise Program-level note on
     [#359](https://github.com/RivRetrieve/RivRetrieve/issues/359) recording the
     settled v1 scope (`{1, 2, 10, 4}`, `CORE`+`ADDITIONAL`, updated station
     counts), the lake-only exclusion of parameter `3` (`Vattenstånd`), and the
     upstream `corrected-archive` CSV-only format change (`data.json` →
     `HTTP 406`);
   - post a concise, safe public handoff summary on
     [#1484](https://github.com/RivRetrieve/RivRetrieve/issues/1484) (keeping
     private originals out of public issues and this repository), mark `#1484`
     complete (closed), and confirm `#870` stays `- [ ] 🚧` (not ticked until
     Step 8 merges into `main`).

Step 1 is complete when the manifest-bound Step 1 originals and continuing
private research record in `RivRetrieve/verification-evidence` substantiate
every source, access, terms, and scope claim above, `#870` is current, `#359`
carries the Program-level scope update, and the safe public handoff summary is
posted on `#1484`. Stop at the Step 1 handoff; do not begin Steps 2–7.
