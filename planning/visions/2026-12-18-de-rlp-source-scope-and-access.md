# Germany (Rhineland-Palatinate): LfU RLP Wasserportal (`de_rlp`) — source, scope and access

Establish Step 1 of the `de_rlp` provider port: who measures and publishes
Rhineland-Palatinate's state river hydrometric data, which stations and
observation products RivRetrieve will cover in v1, which programmatic routes
are permitted and reachable, and under what licence and attribution terms.
Later Efforts build the station catalogue, series semantics, retrieval
behavior, provider integration, verification, and user documentation on this
boundary.

Verified completion of the Step 1 work below completes
[#1352](https://github.com/RivRetrieve/RivRetrieve/issues/1352), Step 1 of
[Program #1302](https://github.com/RivRetrieve/RivRetrieve/issues/1302)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access)
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/de-rlp` as the base branch for all
PRs in Steps 1–7 (**never `main`**). Step 1 itself makes **no provider code or
catalogue changes in `RivRetrieve/RivRetrieve`**; its deliverables are the
verified Step 1 originals and initial continuing private research record in
`RivRetrieve/verification-evidence`, the safe public handoff summary on
`#1352`, and keeping tracker `#870` current (marked `- [ ] 🚧` when Step 1
execution starts). Exploratory notes in `#1302` (2026-12-17) are leads to
re-verify against genuine responses, not adopted authority.

## Source and access

- **Publisher and network:** Landesamt für Umwelt Rheinland-Pfalz (LfU RLP),
  Kaiser-Friedrich-Straße 7, 55116 Mainz (Abteilung Gewässerschutz / Abteilung
  Hydrologie; *Datenzentrale der Wasserwirtschaft Rheinland-Pfalz*),
  publishing Rhineland-Palatinate's state river gauge network via
  `https://wasserportal.rlp-umwelt.de` and its REST service
  `https://restdienste.rlp-umwelt.de/webservices/lfu/v01/`.
- **Provider identity and working access kind:** `provider_id` is `de_rlp`.
  Adopt anonymous `LiveStages` (`required_credentials=()`,
  `optional_credentials=()`) over HTTPS `GET` against
  `https://restdienste.rlp-umwelt.de/webservices/lfu/v01/` (JSON default;
  `?format=csv` is also supported), confirming access behavior against retained
  genuine originals.
- **Request pacing and published limits:** No numeric rate limit is published;
  `/service/testseite-rest` gives only a polite-use note (*"Bitte fragen Sie
  nur so oft ab wie nötig"*) plus a per-request cap of **500,000 rows** and
  **120 seconds**. Use RivRetrieve's conservative shared default
  (`DEFAULT_SERVICE_POLICY`: `1.0 s` minimum interval, serial
  `max_in_flight=1`) for Step 1 probes and as the working baseline for the
  `PublisherServicePolicy` (`service_policies`) declared in Step 5 unless Step
  4 uncovers throttling or a stricter published limit.
- **Route access and `robots.txt` (probed 2026-12-18; retain and verify in
  Step 1):**
  - Observation path template:
    `https://restdienste.rlp-umwelt.de/webservices/lfu/v01/{Auflösung}/{Messgröße}[/{Messstelle}]`
    where `{Auflösung}` is `PTM` or `P15`, `{Messgröße}` is `W` or `Q`, and
    `{Messstelle}` is optional (one station ID, comma-separated IDs, or omitted
    to query all stations in one request).
  - `https://wasserportal.rlp-umwelt.de/robots.txt` returned `HTTP 200` and
    disallows only TYPO3 internals (`/t3lib/`, `/typo3/`, `/typo3conf/`,
    `/typo3temp/`); all public pages and endpoints are allowed.
  - `https://restdienste.rlp-umwelt.de/robots.txt`,
    `https://geodienste-wasser.rlp-umwelt.de/robots.txt`, and
    `https://aksam-web.rlp-umwelt.de/robots.txt` returned `HTTP 404` (no
    crawler restrictions).
  - `start` accepts **ISO-8601 durations only** (e.g., `PT6H`, `P30D`, `P1Y`);
    an ISO calendar date such as `start=2026-12-01` returned `HTTP 400`
    (`Ungueltiges Periodenformat`). Omitting `start` returns the entire
    available rolling window up to the request time.
  - An invalid station ID (`0000000000`) returned `HTTP 404`
    (`{"error":"Keine Daten gefunden","code":-2}`); `/service/testseite-rest`
    also documents `HTTP 404` for *"keine Daten im Zeitraum"* (empty window),
    while unsupported parameter path segments such as `PTM/WT/...` returned
    `HTTP 404` (`Resource not found.`). Full valid-station empty-window vs
    expired-retention vs invalid-station distinction is verified in Step 4.
- **Upstream draft-API status (risk to record and document):** LfU's REST
  documentation page (`https://wasserportal.rlp-umwelt.de/service/testseite-rest`)
  explicitly labels the API a draft (*"Entwurf, Feldnamen können sich noch
  ändern"*), still contains unfilled template placeholders (`[LIZENZ]`,
  `[EINHEIT, z. B. cm]`, `[Zeitbezug]`, `[Intervall]`, `[Kontaktadresse]`), and
  links `/fileadmin/user_upload/rest/openapi-pegel.yaml`, which returned
  `HTTP 403 Forbidden` on 2026-12-18. Live JSON responses already return
  `{"id", "Station", "Timestamp", "Parameter", "Value"}` rather than the German
  field names (`messstelle`, `messdatum`, `messgroesse`, `messwert`) printed on
  the draft page. Proceeding with v1 now is a settled maintainer choice; record
  the draft notice and `403` OpenAPI witness in the private research record and
  document the upstream draft status for users in Step 7.

## Settled product and catalogue scope

### In-scope observation products (REST `v01` only)

Scope v1 strictly to the four live observation routes on
`https://restdienste.rlp-umwelt.de/webservices/lfu/v01/`. Descriptions below
("daily mean", "15-minute") are working scope descriptions from LfU's
documentation and live probes; formal physical meaning, units, time zone/DST,
and `PhysicalFacts` evidence are established independently in Step 3
([#1354](https://github.com/RivRetrieve/RivRetrieve/issues/1354)).

1. **`PTM/Q`** — ~2-year rolling daily mean discharge (`729` rows spanning
   `2024-12-19` to `2026-12-17` at `2718040300` with `start` omitted; `117`
   stations observed in a 3-day probe on 2026-12-18).
2. **`PTM/W`** — ~2-year rolling daily mean stage (`121` stations observed in a
   3-day probe on 2026-12-18).
3. **`P15/Q`** — ~3-month (~91-day) rolling 15-minute discharge (`132` stations
   observed in a 6-hour probe on 2026-12-18; shorter than `PTM`'s 2-year
   retention, correcting the impression in `#1302`).
4. **`P15/W`** — ~3-month (~91-day) rolling 15-minute stage (`8,737` rows
   spanning `2026-09-18 10:15:00` to `2026-12-18 10:15:00` at `2718040300` with
   `start` omitted; `159` stations observed in a 6-hour probe on 2026-12-18).

All REST `v01` observations are explicitly flagged by LfU as *ungeprüfte
Rohdaten* (unchecked raw data, subject to retrospective revision). Water
temperature is not published on REST `v01`.

### Station catalogue boundary

- **Single authoritative v1 catalogue source:** Use REST
  `https://restdienste.rlp-umwelt.de/webservices/lfu/v01/P/info/messstellen`
  only (**138 state river gauges** probed 2026-12-18; JSON fields `id`,
  `messstelleNr`, `messstelle`, `gewaesser`, `pnp`, `rechtswert`, `hochwert`;
  CSV also includes `Messstart=210`). This covers 100% of active `PTM/Q` and
  `PTM/W` stations and provides uniform gauge-zero (`pnp`) metadata (`136/138`
  populated, mixing `DHHN2016` and `DHHN92`; `2` null).
- **Reconciled `pyproj` and `de_pegelonline` facts:** `pyproj>=3.8.0` is
  already a runtime dependency on `main` (`pyproject.toml`), so reprojecting
  native `EPSG:25832` coordinates (`rechtswert`, `hochwert`) to `EPSG:4326` in
  Step 2 is not a dependency blocker (all 138 stations reproject cleanly inside
  Rhineland-Palatinate: `lon [6.1540, 8.3514]`, `lat [48.9900, 50.8247]`).
  Cross-checking against `de_pegelonline` on `main` confirmed **zero station
  overlap** (all 138 are RLP state tributary gauges; none are federal
  Rhine/Mosel/Saar/Lahn gauges, with the nearest `de_pegelonline` station
  `> 1.25 km` away on a different river).
- **Explicitly excluded stations outside `/P/info/messstellen`:** GeoServer WFS
  `messstellen:pegel` (`https://geodienste-wasser.rlp-umwelt.de/geoserver/messstellen/wfs`,
  `151` features, native `EPSG:4326`, no `pnp`) overlaps `128/138` REST gauges
  and lists `23` additional gauges (`22` of which emitted `P15/W` and `12`
  emitted `P15/Q` on 2026-12-18); another `8` station IDs emitted `P15/W` (`1`
  emitted `P15/Q`) while appearing in neither REST `messstellen` nor WFS
  `pegel`. By settled maintainer scope, v1 does **not** merge WFS into the
  catalogue: those `22` WFS-only and `8` uncatalogued `P15`-only IDs are
  excluded from v1 and documented as a known limitation.

### Explicit exclusions (deferred out of v1)

- **AKSAM Download-Assistent (`https://aksam-web.rlp-umwelt.de/aksam`):** Holds
  multi-decade daily `Q` (`m³/s`) and `W` (`cm`) back to `1945` across the same
  138 stations (e.g., `2718040300` Altenahr `01.11.1945`–`17.12.2026`) plus
  quality-checked 15-minute data (`geprüfte Daten`). Excluded from v1 because
  walking its stateful PrimeFaces/JSF wizard to the final `Übersicht` screen
  confirmed that even a 10-row export has **email-only delivery**
  (`Download-Link per EMail erhalten`; no direct HTTP download). Retain a
  witness of this boundary in Step 1 so future contributors understand why
  multi-decade/checked archives are deferred.
- **Seasonal river water temperature widget
  (`https://wasserportal.rlp-umwelt.de/auskunftssysteme/tageswerte` ->
  `/?gettageswerte=1`):** Excluded from v1 because it is an undocumented TYPO3
  chart widget serving summer-only (`1 May`–`31 Aug`, `2018`–`2026`) daily
  cross-section data across only `7` points (mostly federal WSV gauges plus
  `Dietersheim`), without station IDs or coordinates in the JSON and with
  chart-padding artifacts.

## Terms, licence, and attribution

Live inspection on 2026-12-18 superseded `#1302`'s exploratory `DL-DE BY 2.0`
lead (which does not appear on Wasserportal):

- **Adopted v1 licence:** Adopt Wasserportal's current site-wide licence page
  (`https://wasserportal.rlp-umwelt.de/service/lizenz-und-quellenangaben`,
  bearing a 2026 example date), which explicitly declares **Creative Commons
  Attribution 4.0 International (`CC BY 4.0`)** for *"Alle hier
  bereitgestellten Daten und Dienste"* with permission to edit, transform, and
  redistribute subject to attribution:
  `Landesamt für Umwelt RLP. Lizenz: CC BY 4.0. Abgerufen am [Datum des Abrufs]. Datenstand: [Letzte Änderung]. Link zu den Daten: [URL/GetCapabilities]. Daten verändert: [Art der Veränderung].`
  Record exact verbatim German substrings for both the `CC BY 4.0` grant and
  attribution text in the private research record so Step 2
  `SourceStatement.exact_text` provenance checks pass cleanly without
  paraphrasing.
- **Leftover page discrepancies to retain and document transparently:** Retain
  verbatim original captures of all relevant terms/metadata pages in
  `RivRetrieve/verification-evidence` and record these inconsistencies honestly
  in the private research record and Step 7 user docs:
  1. `https://wasserportal.rlp-umwelt.de/service/testseite-rest` still displays
     the unfilled template placeholder `[LIZENZ]` alongside *"Bitte als Quelle
     „Landesamt für Umwelt Rheinland-Pfalz“ angeben"*.
  2. The older page
     `https://wasserportal.rlp-umwelt.de/wasserportal-rlp/nutzungsbedingungen`
     (linked from the Impressum breadcrumb) states *"Diese Daten dürfen
     weiterverarbeitet, aber inhaltlich nicht verändert werden"* without naming
     an open licence.
  3. The 2023 GeoPortal RLP ISO-19139 WMS record
     (`cb2c1c32-f10b-b53f-37ee-606171b04b2b`, harvested into GovData under EU
     High-Value Dataset Regulation `2023/138`) still carries a stale
     `cc-nc-3.0` string on the old WMS metadata entry.
- **Agency correspondence policy:** No external inquiry to LfU RLP is required
  for Step 1 under the settled maintainer decision above. Do not send external
  agency correspondence without explicit maintainer authorization.

## Known material unknowns carried forward

Record each material unknown in the private research record together with the
implementation or user claim it affects, without guessing in Step 1:

- **Units on REST `v01` (`[EINHEIT]` placeholder on `/service/testseite-rest`):**
  Affects Step 3 ([#1354](https://github.com/RivRetrieve/RivRetrieve/issues/1354))
  admission and conversion (`W` in `cm`, `Q` in `m³/s` appear consistent with
  live values and AKSAM's explicit parameter labels, but must be verified
  independently in Step 3 without assuming uniformity across all stations).
- **Time zone, DST transitions, and daily aggregation boundary (`[Zeitbezug]`
  placeholder on `/service/testseite-rest`):** Affects Step 3
  ([#1354](https://github.com/RivRetrieve/RivRetrieve/issues/1354)) timestamp
  interpretation (`MEZ` vs `Europe/Berlin` across DST transitions, and whether
  `PTM` timestamps represent `00:00`–`24:00` local daily means).
- **Statistics and null semantics:** Affects Step 3
  ([#1354](https://github.com/RivRetrieve/RivRetrieve/issues/1354)) — confirm
  `PTM` daily mean vs `P15` statistic (`Unknown` vs instantaneous) and why
  trailing/missing `P15` rows emit `"Value": null`.
- **Gauge-zero datum mix (`DHHN2016` vs `DHHN92` vs 2 null `pnp` values) and
  per-station product coverage:** Affects Step 2
  ([#1353](https://github.com/RivRetrieve/RivRetrieve/issues/1353)) catalogue
  metadata and `station_products` membership across all 138 stations.
- **Windowing, retention cutoff, and 500k-row / 120 s cap behavior:** Affects
  Step 4 ([#1355](https://github.com/RivRetrieve/RivRetrieve/issues/1355))
  request planning, rolling-window boundary behavior, and distinguishing
  expired retention (`HTTP 404`) from unavailable station/product or server
  errors.
- **Upstream schema stability:** Because `/service/testseite-rest` is marked as
  a draft and live JSON keys already differ from the draft text, Steps 3–5
  should keep strict parser contract checks so any upstream rename fails
  loudly rather than silently producing null or shifted series.

## Downstream boundaries (out of scope for Step 1)

- **Step 2 ([#1353](https://github.com/RivRetrieve/RivRetrieve/issues/1353)):**
  Station catalogue builder, `EPSG:25832` -> `EPSG:4326` reprojection, `pnp`
  datum parsing, exhaustive `station_products` membership for the 138 REST
  stations, and approved packaged artifacts.
- **Step 3 ([#1354](https://github.com/RivRetrieve/RivRetrieve/issues/1354)):**
  `SourceIdentity`, `PhysicalFacts`, unit and time-zone/DST verification,
  statistic confirmation, and any applicable `AnnotationSchema` definitions.
- **Step 4 ([#1355](https://github.com/RivRetrieve/RivRetrieve/issues/1355)):**
  ISO-8601 duration `start=` windowing, rolling retention cutoffs, 500k-row /
  120 s cap handling, error semantics, and transport-policy confirmation.
- **Steps 5–8 ([#1356](https://github.com/RivRetrieve/RivRetrieve/issues/1356)–[#1359](https://github.com/RivRetrieve/RivRetrieve/issues/1359)):**
  Provider integration on `port/de-rlp`, verification (including evaluating
  `CAMELS-DE` and/or `E-STREAMS` as bounded observational comparison leads),
  user documentation (`docs/providers/de_rlp.md`), and Step 8 manual review by
  Thiago Nascimento before merging `port/de-rlp` into `main` and ticking
  `#870`.

## Evidence, verification, and handoff

No `de-rlp` record exists yet in the private
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
repository. Follow `verification-evidence`'s own branch and archive-intake
conventions during Step 1:

1. **Mark Step 1 in progress on tracker `#870` when execution starts:** Fetch
   the latest body of [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
   immediately before editing and change only `de_rlp`'s line from `- [ ]` to
   `- [ ] 🚧`, appending a short status note naming `port/de-rlp` and `#1352`
   per [provider-ports.md](../../docs/maintenance/provider-ports.md#keep-the-provider-ports-tracker-current).
2. **Acquire and archive genuine Step 1 originals:** Capture and intake
   manifest-bound originals with receipts covering:
   - `robots.txt` responses for `wasserportal.rlp-umwelt.de` (`200`) and
     `restdienste.rlp-umwelt.de` (`404`, plus `geodienste-wasser` and
     `aksam-web` if checked);
   - verbatim HTML captures of
     `https://wasserportal.rlp-umwelt.de/service/lizenz-und-quellenangaben`,
     `https://wasserportal.rlp-umwelt.de/service/testseite-rest`,
     `https://wasserportal.rlp-umwelt.de/wasserportal-rlp/nutzungsbedingungen`,
     `https://wasserportal.rlp-umwelt.de/wasserportal-rlp/impressum`, and the
     `HTTP 403` witness for
     `https://wasserportal.rlp-umwelt.de/fileadmin/user_upload/rest/openapi-pegel.yaml`
     (plus the GeoPortal ISO-19139 XML witness if documenting that discrepancy);
   - genuine REST `v01` metadata and observation samples:
     `/P/info/messstellen` (JSON and `?format=csv`), short-window all-station
     probes (`PTM/Q?start=P3D`, `PTM/W?start=P3D`, `P15/Q?start=PT6H`,
     `P15/W?start=PT6H`) to substantiate station-coverage and exclusion counts,
     single-station full-rolling-span samples for `PTM` and `P15` confirming
     ~2-year vs ~91-day retention, plus error witnesses (`HTTP 400` on an
     ISO-date `start`, `HTTP 404` on an invalid station, `HTTP 404` on
     `PTM/WT/...`, and optionally a valid-station empty-window witness if
     observed);
   - exclusion boundary witnesses: GeoServer WFS `messstellen:pegel`
     `GetCapabilities` / `GetFeature` sample (documenting the excluded WFS-only
     `P15` gauges), AKSAM entry/final `Übersicht` witness (confirming
     email-only delivery), and `tageswerte` page / `/?gettageswerte=1` witness
     (confirming seasonal summer-only 7-point scope).
3. **Create the single continuing private research record:** Author the
   continuing provider research record in `RivRetrieve/verification-evidence`
   following its `<provider>-source-access.md` naming convention (e.g.,
   `research/de-rlp-source-access.md`), strictly scoped to Step 1 (verified
   publisher and access facts, `robots.txt`, settled scope and exclusions,
   verbatim licence and attribution excerpts including leftover page
   discrepancies, dated live checks, corrections against `#1302`, and material
   unknowns with downstream impacts). Later Efforts extend this same file
   rather than creating parallel records.
4. **Public handoff:** Once the retained Step 1 originals and continuing private
   research record substantiate every claim above, post a concise, safe public
   handoff summary on
   [#1352](https://github.com/RivRetrieve/RivRetrieve/issues/1352) (keeping
   private originals out of public issues and this repository), leave `#1352`
   appropriately updated, and ensure `#870` accurately reflects Step 1's status.

Step 1 is complete when the manifest-bound Step 1 originals and continuing
private research record in `RivRetrieve/verification-evidence` substantiate every
source, access, terms, and scope claim above, `#870` is current, and the safe
public handoff summary is posted on `#1352`. Stop at the Step 1 handoff; do not
begin Steps 2–7.
