# Germany (Berlin): Wasserportal Berlin (`de_berlin`) — source, scope and access

Establish Step 1 of the `de_berlin` provider port: who measures and publishes
Berlin's surface-water hydrological observations, which stations, operators,
quantities, aggregations, and programmatic formats RivRetrieve will cover in v1,
which access kind is adopted, and under what official licence and attribution
terms the data may be reused. Later Efforts build the station catalogue, series
semantics, retrieval behavior, provider integration, verification, and user
documentation on this boundary.

Verified completion of the Step 1 work below completes
[#1834](https://github.com/RivRetrieve/RivRetrieve/issues/1834), Step 1 of
[Program #338](https://github.com/RivRetrieve/RivRetrieve/issues/338) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access)
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/de-berlin` as the base branch for all
PRs in Steps 1–7 (**never `main`**). `port/de-berlin` exists on GitHub (branched
from `main`); reuse it. Across Steps 1–7, keep all port changes inside
`src/rivretrieve/_internal/providers/de_berlin/`, tests, and docs, and **never
modify shared-engine code on `port/de-berlin`** (any needed shared-engine
capability must be designed, reviewed, and merged separately on `main` first).
Step 1 itself makes **no provider code or catalogue changes in
`RivRetrieve/RivRetrieve`**; its deliverables are the verified Step 1 originals
and initial continuing private research record in
`RivRetrieve/verification-evidence`, keeping tracker `#870` current (marked
`- [ ] 🚧`), and the safe public handoff summary on `#1834`. Earlier exploratory
notes in `#338` (`2026-09-22`–`2026-09-23`) are leads to verify against retained
genuine originals, not adopted authority. Do not initiate external agency
correspondence during Step 1 without explicit maintainer authorization.

## Source and access

- **Publisher and platform:** **Senatsverwaltung für Mobilität, Verkehr,
  Klimaschutz und Umwelt (SenMVKU)**, Am Köllnischen Park 3, 10179 Berlin
  (technical operation: *Senatsverwaltung für Stadtentwicklung, Bauen und
  Wohnen*, Württembergische Straße 6, 10707 Berlin), publishing **Wasserportal
  Berlin** (`https://wasserportal.berlin.de/`).
- **Provider identity and adopted access kind:**
  - `provider_id = "de_berlin"`, `countries = ("DEU",)`,
    `required_credentials = ()`, `optional_credentials = ()`.
  - Adopt anonymous **`LiveStages`** over stateless HTTPS `GET` endpoints on
    `https://wasserportal.berlin.de/station.php`. Each station, parameter
    (`thema`), aggregation (`sreihe`), and start date (`sdatum`) is requested on
    demand without credentials or bulk archive compilation.
- **Route inventory and live reachability (probed `2026-12-31`; retain and
  verify in Step 1):**
  - `https://wasserportal.berlin.de/robots.txt`: `HTTP 404` (no `robots.txt`
    restrictions published). No numeric rate limit is published; adopt
    conservative default pacing in `PublisherServicePolicy`.
  - `https://wasserportal.berlin.de/download/` and
    `https://wasserportal.berlin.de/download/wasserportal_berlin_getting_data.pdf`
    (`2026` edition, 10 pages): official API guide documenting base URL,
    `dl-by-de/2.0` licence, `station.php` query parameters, CSV (`smode=c`), and
    WaterML 2.0 XML (`smode=x`).
  - `https://wasserportal.berlin.de/start.php?anzeige=tabelle_ow&messanzeige=ms_all`
    (identical row set to `messanzeige=ms_ow_berlin`, `text/html; charset=ISO-8859-15`):
    `227` surface-water station rows.
  - `https://wasserportal.berlin.de/station.php?anzeige=d&station=<id>&thema=<thema>&sreihe=<sreihe>&smode=<c|x>&sdatum=<dd.mm.yyyy>`:
    stateless observation downloads in CSV (`smode=c`, `text/csv; charset=utf-8`
    header with Latin-1/ISO-8859-15 bytes such as `Gewässer` = `0xE4`) and
    WaterML 2.0 XML (`smode=x`, `text/xml; charset=utf-8`).
  - `https://wasserportal.berlin.de/station.php?anzeige=i&thema=<ows|wws|owq>&station=<id>`
    and `anzeige=d` (without `smode`): station info pages (publishing
    `Pegelnullpunkt (m +NHN)`, `Flusskilometer`, `Betreiber`, `Ausprägung`,
    `Anmerkung`, and series start dates).
  - `https://wasserportal.berlin.de/impressum.php` (`HTTP 200`): official
    publisher legal notice (*Herausgeber*, *Technischer Betrieb*, *Haftungshinweis*,
    *Urheberrecht*).
  - `https://datenregister.berlin.de/api/3/action/package_show?id=wasserportal-berlin`
    (`HTTP 200` JSON) and `https://www.govdata.de/dl-de/by-2-0` (`HTTP 200` HTML):
    Berlin Open Data CKAN metadata and canonical German licence text.

## Licence, terms, and attribution

- **Official licence:** **`Datenlizenz Deutschland – Namensnennung – Version 2.0`**
  (`dl-de-by-2.0` / `dl-by-de/2.0`, `https://www.govdata.de/dl-de/by-2-0`),
  stated explicitly in both `wasserportal_berlin_getting_data.pdf` (Section 1.2)
  and Berlin's official CKAN dataset `wasserportal-berlin` (`isopen: true`,
  `license_id: "dl-de-by-2.0"`,
  `license_title: "Datenlizenz Deutschland – Namensnennung – Version 2.0"`).
- **Official attribution instruction:** CKAN `attribution_text`:
  `"Wasserportal Berlin / [Titel des Datensatzes/ Nummer der Messstelle]"`.
  Record verbatim original-language clauses from the retained recordings
  (`verified_public_recording` `exact_text` parity in Step 2; never place
  translations or paraphrases in `exact_text`).
- **Third-party operator note (`WSV` and `Land Mecklenburg-Vorpommern`):**
  `wasserportal_berlin_getting_data.pdf` states that Wasserportal Berlin provides
  all data under `dl-by-de/2.0`, while station info pages for `thema=wws`
  identify `Betreiber: WSV` and `Betreiber: Land Mecklenburg-Vorpommern`. Step 1
  verifies the retained `582740` (WSV) and `5811000` (Land MV) witness pages for
  any station-level restriction and records exact wording in the private research
  note; Step 2 confirms across all `41` non-Berlin-operated stations during full
  metadata capture. Inclusion of WSV and Land MV gauges in v1 remains contingent
  on finding no restrictive terms.

## Adopted v1 scope and explicit exclusions

- **Hosted hydrometric stations in scope (`118` rows, all `Projektion = UTM 33N`):**
  - `65` **Land Berlin** gauges (`50` `Wasserstand` + `15` `Wasserstand | Durchfluss`,
    served under `thema=ows`, `odf`, `owt`).
  - `12` **Land Berlin** water-quality stations (`7` `Online-Messstelle` + `5`
    `Messstation`, table links `thema=owq`, live-confirmed to serve `thema=owt`
    water temperature).
  - `40` **WSV** federal waterway gauges + `1` **Land Mecklenburg-Vorpommern**
    gauge (`5811000` *Bolt OP*, Bolter Kanal), hosted directly on Wasserportal
    Berlin under **`thema=wws` (stage)** and **`thema=wdf` (discharge)** (not
    `ows`/`odf`), contingent on Step 1 witness checks and Step 2 full-table
    confirmation finding no restrictive terms. Retaining WSV gauges adds
    multi-decade historical daily stage (e.g., back to `1990` on `582740`)
    beyond `de_pegelonline`'s rolling 31-day window; overlap with
    `de_pegelonline` (WSV) and `de_niwis` (`1` `DEBE` station) will be
    documented explicitly in Step 7.
- **Explicit station exclusions (`109` rows):**
  - `14` **Land Brandenburg** rows (all `14` `GK4` rows in `tabelle_ow`: `8`
    `Wasserstand`, `4` `Online-Messstelle`, `2` `Messstation`): live table links
    point exclusively to external portals (`pegelportal.brandenburg.de`,
    `lfu.brandenburg.de`), and `wasserportal.berlin.de/station.php` returns
    `"Es konnte keine Messstelle ... gefunden werden!"` with 0-byte CSVs.
    Excluding these external-link rows also removes the `GK4` coordinate system
    and its zone-prefix scaling quirk from `de_berlin`; all `118` hosted stations
    are `UTM 33N` (`EPSG:32633`).
  - `56` **Land Berlin `Probenahme`** (`thema=opq`) and `39` **Land Berlin
    `Badegewässerqualität`** (`thema=bgqs`, all `WGS 84` rows): confirmed 0-byte
    responses for `ows` and `owt`.
- **Quantities, aggregations, and dual-format route scope (v1):**
  - **Quantities:** surface-water **stage** (`ows`, `wws`), **discharge**
    (`odf`, `wdf`), and **water temperature** (`owt`).
  - **Aggregations to evaluate and include where live evidence establishes
    admissible physical facts:** daily (`tw` — mean for `ows`/`wws`/`odf`/`wdf`;
    min/mean/max + timestamps for `owt`), monthly (`mw` — min/mean/max +
    timestamps where populated), and 15-minute (`ew` — rolling last 5 years per
    download UI; defined as 15-minute arithmetic mean in CKAN notes).
  - **Dual-format route scope (`smode=c` CSV and `smode=x` WaterML 2.0 XML):**
    Keep both CSV and WaterML XML in scope. Live `2026-12-31` probes revealed
    that Wasserportal Berlin switched `ows`/`wws` stage exports from `cm` to
    `Wasserstand in m+NHN` since `2026-09-22`, and CSV `tw`/`mw` stage truncates
    or rounds `m+NHN` to whole meters (`32`, `29`, `46`, `31`) whereas WaterML
    XML (`smode=x`) preserves full `0.01 m` centimeter precision (`32.33`,
    `29.37`, `45.64`, `30.73`). Conversely, CSV (`smode=c`) carries multi-column
    daily `owt` and monthly `mw` min/mean/max plus occurrence timestamps and
    compact 15-minute `ew` downloads (already `0.01 m` precision). Exact
    per-product format selection belongs to Steps 3–4.
- **Explicit parameter exclusions (no shared-engine changes on `port/de-berlin`):**
  - Water-quality (`olf`, `oph`, `oog`, `oos`, `opq`), soil (`bbf`, `bbt`), and
    groundwater (`gws`, `gwq`) parameters are excluded upfront because the shared
    engine admits only `discharge`, `stage`, and `temperature` and provider ports
    must not modify shared-engine code on `port/de-berlin`.

## Material upstream caveats recorded for Steps 2–4

1. **Stage `m+NHN` sentinel shift:** In `2026-12-31` live stage responses
   (`ows` and `wws`, both CSV and XML), missing days where raw stage was
   `-777 cm` appear shifted by `Pegelnullpunkt`: `Pegelnullpunkt + (-7.77 m)`
   (e.g., `31.41 - 7.77 = 23.64 m+NHN` on `5865300`, `28.85 - 7.77 = 21.08` on
   `5870400`, `27.99 - 7.77 = 20.22` on `582740`), even though the CSV header
   still prints `"Fehlwerte: -777"`. Step 2 must verify `Pegelnullpunkt`
   availability across all stage stations, and Step 3 must establish a defensible,
   evidence-backed rule for stage sentinel detection and vertical reference.
2. **Duplicate summer dates on Land Berlin `tw`/`mw`:** After DST spring-forward,
   Land Berlin `ows`/`odf` daily (`tw`) and monthly (`mw`) exports emit two
   identical rows per date/month (`T00:00:00+00:00` and `T01:00:00+00:00` in
   XML; duplicate calendar dates in CSV), while WSV `wws` `tw` does not. Step 3
   and Step 4 must characterize this across seasons and operators.
3. **15-minute `ew` rolling retention and chunking:** The download UI states
   *"Letzten 5 Jahre"* (matching `#338`'s `2021-09-23` cutoff on `2026-09-22`),
   whereas CKAN notes mention 12 months. Step 4 must establish exact `ew`
   response window bounds and chunking behavior.
4. **Encoding mismatch:** CSV responses advertise `charset=utf-8` in HTTP
   headers while sending Latin-1/ISO-8859-15 bytes (`Gewässer` = `0xE4`); XML
   responses also contain Latin-1 unit characters (`°C`, `m³/s`) despite
   `<?xml version='1.0' encoding='UTF-8'?>`.

## Evidence, verification, and handoff

No `de_berlin` record exists yet in the private
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
repository. Execute Step 1 against `main` in `RivRetrieve/verification-evidence`
(via an effort branch such as `effort/1834-de-berlin-source-access` merged into
`verification-evidence` `main` after independent review):

1. **Keep tracker `#870` current:** Confirm `de_berlin` is marked `- [ ] 🚧`
   with `port/de-berlin` and `#1834` (if editing `#870`, fetch the latest body
   immediately before editing with `gh issue view 870 --json body` and change
   only `de_berlin`'s line; never tick `- [x]` until Step 8 merges into `main`).
2. **Acquire, package, publish, and validate genuine Step 1 originals:** Stage
   temporary captures and the independent `archive fetch` validation directory
   outside source checkouts per `docs/maintenance/evidence.md`. Publish a
   manifest-bound collection (`de_berlin-access-<YYYY-MM-DD>-v1`) to
   `RivRetrieve/verification-evidence` GitHub Releases, register it in
   `inventory/collections.json`, validate via `python -B -m archive validate`
   and an independent `python -B -m archive fetch` SHA-256 parity check, and
   delete temporary local staging directories immediately after parity passes.
   If minor live station-count drift occurs on capture day with the same table
   structure and open `dl-de-by-2.0` licence, record the actual retained counts
   and note the delta against `2026-12-31`; pause and escalate to the maintainer
   on any material contradiction (such as revoked/restrictive terms, removed
   routes, or unexpected format/licence changes). Include retained originals
   with HTTP receipts covering:
   - `start.php?anzeige=tabelle_ow&messanzeige=ms_all` (station table, `227`
     rows);
   - `download/` directory index and
     `download/wasserportal_berlin_getting_data.pdf`;
   - `impressum.php`, Berlin Open Data CKAN `package_show?id=wasserportal-berlin`,
     and `https://www.govdata.de/dl-de/by-2-0`;
   - `robots.txt` (`HTTP 404` receipt);
   - Representative station info/download pages covering every in-scope `thema`
     family (`5865300` and `5870400` for `ows`/`odf`/`owt`, `141` for `owq`/`owt`,
     `582740` for WSV `wws`, and `5811000` for Land MV `wws`);
   - Small genuine observation samples covering both CSV (`smode=c`) and WaterML
     XML (`smode=x`) across Land Berlin (`ows`, `odf`, `owt`), Land Berlin `owq`
     (`141` `owt`), WSV (`582740` `wws`), and Land MV (`5811000` `wws`, `wdf`),
     spanning daily (`tw`), monthly (`mw`), and short 15-minute (`ew`) windows,
     plus empty-response witnesses for excluded Brandenburg (`5825500`),
     `Probenahme` (`602`), and `Badegewässerqualität` (`B334`).
3. **Create the single continuing private research record:** Author
   `research/de-berlin-source-access.md` in `RivRetrieve/verification-evidence`
   (merged to `main` via PR), documenting verified publisher/operator identity,
   route inventory, `robots.txt`, verbatim `dl-de-by-2.0` terms and attribution
   verified against raw retained bytes, station/operator breakdown (`118` hosted
   `UTM 33N` vs `109` excluded), reconciliation against `#338` (including the
   `cm` → `m+NHN` change, CSV integer rounding, `Pegelnullpunkt - 7.77` sentinel
   shift, duplicate summer timestamps, and `wws`/`wdf` routes), overlap with
   `de_pegelonline` and `de_niwis`, and material unknowns with downstream
   impacts. Later Efforts extend this same file.
4. **Public handoff:** After the `verification-evidence` PR merges to `main`,
   post a concise, safe public handoff summary on
   [#1834](https://github.com/RivRetrieve/RivRetrieve/issues/1834) (keeping
   private originals out of public issues and this repository), mark Effort
   `#1834` complete (closed), and keep `#870` marked `- [ ] 🚧`.

Step 1 is complete when the manifest-bound Step 1 originals and continuing
private research record in `RivRetrieve/verification-evidence` substantiate every
source, access, terms, and scope claim above, `#870` is current, and the safe
public handoff summary is posted on `#1834`. Stop at the Step 1 handoff; do not
begin Steps 2–7.
