# Germany (Bavaria) LfU GKD Bayern (`de_bayern`): source, scope and access

Establish Step 1 of the `de_bayern` provider port: who publishes GKD Bayern river
data, which stations and products RivRetrieve will cover, which routes are
permitted, and under what terms. Later Efforts build the catalogue, series
semantics, retrieval behavior, integration, verification, and documentation on
this boundary.

Verified completion of the Step 1 work below completes
[#1219](https://github.com/RivRetrieve/RivRetrieve/issues/1219), Step 1 of
[Program #876](https://github.com/RivRetrieve/RivRetrieve/issues/876) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access)
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/de-bayern` as the base branch for
all PRs in Steps 1–7 (**never `main`**). Step 1 itself makes **no provider code
or catalogue changes in `RivRetrieve/RivRetrieve`**; its deliverables are the
verified Step 1 originals and reconciled private research record in
`RivRetrieve/verification-evidence`, the safe public handoff summary on #1219,
and keeping tracker #870 current. Earlier exploratory research in #876 and the
superseded single-PR run (#1212, #1217) are leads to verify against genuine
source responses, not adopted authority.

## Source and access

- **Publisher and network:** Bayerisches Landesamt für Umwelt (LfU),
  *Gewässerkundlicher Dienst Bayern (GKD Bayern)* (`https://www.gkd.bayern.de/`),
  publishing river gauges operated primarily by Bavaria's 17 regional
  *Wasserwirtschaftsämter (WWA)* alongside third-party gauges (federal WSV,
  hydropower operators, and neighboring authorities on shared basins).
- **Provider identity and working access kind:** `provider_id` is `de_bayern`.
  Treat `LiveStages` via anonymous HTTPS `GET` (no credentials or API key) as
  the working access kind and confirm it against genuine source responses.
  GKD Bayern's `/de/impressum` states that no official public JSON, CSV, or XML
  API exists.
- **Request pacing:** Follow RivRetrieve's conservative shared default
  (`DEFAULT_SERVICE_POLICY`: `1.0 s` minimum interval, serial `max_in_flight=1`)
  for Step 1 probes and as the working provider policy unless Step 1
  verification uncovers throttling, `Retry-After` headers, or an explicit
  server-load warning.
- **`robots.txt` route boundaries:**
  - **Allowed routes:** Embedded `LfUMap.init` JSON (`EPSG:4326`) on
    `/de/fluesse/{abfluss,wasserstand,wassertemperatur}`, per-station
    *Stammdaten* pages (`/de/fluesse/{product}/{region}/{slug}-{id}`),
    read-only `/download?wertart={tmw|ezw}` info pages (without submitting
    forms), and stateless HTML observation tables (`.../jahreswerte/tabelle`
    and `.../messwerte/tabelle`).
  - **Strictly forbidden routes:** `https://www.gkd.bayern.de/robots.txt`
    disallows `/webservices/`, `/de/downloadcenter/enqueue_download`,
    `/en/downloadcenter/enqueue_download`, `/de/downloadcenter/download`, and
    `/en/downloadcenter/download`. Never request, probe, or automate these
    paths.
  - **Excluded secondary source:** Do not use LfU's GDI INSPIRE shapefile
    (`pegel_epsg4258_shp.zip`); #876 reports it as a stale 2020 snapshot under
    `CC BY-SA 4.0`, and Step 1 does not need to fetch it because `LfUMap.init`
    already provides `EPSG:4326` coordinates.

Verify these access facts directly during Step 1, including the exact
`robots.txt` directives, `/de/impressum` wording, and whether any response
headers, WAF behavior, or access restrictions contradict the leads in #876.

## Terms, attribution, and correspondence

- **Licence:** GKD Bayern's `/de/impressum` licenses *"Download-Daten"* under
  **Namensnennung 4.0 International (CC BY 4.0)**
  (`https://creativecommons.org/licenses/by/4.0/deed.de`).
- **Required attribution (verbatim):**
  `Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de`
- **Verbatim original-language capture:** Record the exact verbatim German
  excerpts from the retained `/de/impressum` original (licence grant,
  attribution clause, "no official API" statement, and any webpage-copyright or
  third-party-operator clauses) so Step 2 can populate `SourceStatement.exact_text`
  without paraphrasing, and note explicitly how the CC BY 4.0 *Download-Daten*
  policy relates to reading HTML `/tabelle` and metadata pages for `dl == "2"`
  stations.
- **No agency correspondence:** Settled — proceed on the published
  `/de/impressum` CC BY 4.0 *Download-Daten* statement and `robots.txt`
  without emailing LfU. Never send external correspondence without explicit
  maintainer authorization.

## Station scope

`de_bayern` covers download-enabled river gauges published on GKD Bayern so
every admitted station falls clearly within GKD's CC BY 4.0 *Download-Daten*
boundary:

- **Download-eligibility boundary (`dl == "2"`):** Admit only download-enabled
  river stations — `dl == "2"` on `/de/fluesse/abfluss` and
  `/de/fluesse/wasserstand`, and verified download-enabled via the read-only
  `/download` info page for `/de/fluesse/wassertemperatur` (where
  `LfUMap.init` leaves `dl` unset). Exclude non-download-enabled gauges
  (`dl != "2"`, where GKD reports *"Für diese Station ist kein Daten-Download
  möglich"* — largely private hydropower, WSV, or external-authority gauges).
- **Defensive exclusion of `v="S"` impoundment/lake stage gauges:** Exclude
  the two `v="S"` river-map stage gauges (`11606353` *Balzhausen HRB Becken*
  and `13134055` *Kissing / Auensee*) defensively even beyond the `dl == "2"`
  filter; #876 reports them as standing/impounded water whose HTML table
  headers mislabel water-surface elevations (`m ü. NHN`) as `[cm]`. Verify
  this exclusion witness in Step 1.
- **Virtual total-river discharge gauges (`(virtuell)`):** Include eligible
  `(virtuell)` discharge stations (computed main-channel + diversion-canal
  totals, used in `CAMELS-DE`). Later Efforts will flag them clearly in
  metadata/annotations and user documentation.
- **Cross-border river gauges:** Include all eligible river gauges published
  by GKD Bayern, including cross-border gauges outside Bavaria (e.g., Hesse
  and Upper Austria), without geographic polygon filtering. Step 7 will
  document overlap with `at_ehyd`, `de_pegelonline`, and any future neighboring
  German state providers (e.g., Baden-Württemberg #884).
- **Excluded non-river GKD themes:** Exclude standing-water lakes
  (`/de/seen/*`), karst springs (`/de/grundwasser/quellschuettung`),
  suspended sediment (`/de/fluesse/schwebstoff`), chemistry grab-sample water
  temperature (`/de/fluesse/chemie`), and derived `/statistik` summaries.
  Record the lake and spring exclusion in the private research record as a
  cross-provider scope question to revisit (matching `ie_epa` and `at_ehyd`).

## Product and resolution scope

Support all three RivRetrieve river quantities across both daily and sub-daily
HTML table routes:

- **Daily (`jahreswerte/tabelle`):** `discharge`, `stage`, and `temperature`
  for all three published daily statistics (`mean`, `max`, `min`), returned
  together in one 4-column HTML table per request.
- **Sub-daily (`messwerte/tabelle`):** `discharge`, `stage`, and `temperature`
  (`Einzelwerte`). #876 reports mixed sub-daily cadences and an upstream HTML
  `MEZ`/`MESZ` shift plus double-DST rendering bug on transition Sundays —
  leads that Steps 3 and 4 will verify directly. Step 1 retains sub-daily in
  scope on the principle that Steps 3–4 will keep any unestablished semantics
  (`frequency`, `statistic`, `time_zone`) honest rather than guessing and
  Step 7 will document verified transition-day caveats clearly for users.

## Boundaries left to later Efforts

Do **not** expand Step 1 into later Efforts; treat parenthetical leads below as
questions for those Efforts to verify:

- **Step 2 ([#1220](https://github.com/RivRetrieve/RivRetrieve/issues/1220)):**
  Exhaustive water-temperature `/download` eligibility verification, exact
  station universe and per-`(station, product)` URL slug storage, *Stammdaten*
  enrichment (checking WT `Geländehöhe` vs. hydrometric fields), catalogue
  builder, and packaged artifacts.
- **Step 3 ([#1221](https://github.com/RivRetrieve/RivRetrieve/issues/1221)):**
  `SourceIdentity`, `PhysicalFacts`, daily `max`/`min` `temporal_support`,
  `vertical_datum` parsing, sub-daily cadence/time-zone/DST verification, and
  series-level annotations (including `(virtuell)` flagging).
- **Step 4 ([#1222](https://github.com/RivRetrieve/RivRetrieve/issues/1222)):**
  Window planning, daily-table request sharing, sub-daily boundary behavior,
  HTML table parsing, `--` null and negative stage handling, empty vs. error
  (`404`/`406`) detection, and verified DST transition-day handling.
- **Steps 5–8 ([#1223](https://github.com/RivRetrieve/RivRetrieve/issues/1223)–[#1226](https://github.com/RivRetrieve/RivRetrieve/issues/1226)):**
  Provider integration, verification (`CAMELS-DE` comparison, historical depth,
  origin certification), user documentation, and Step 8 manual review before
  merging `port/de-bayern` into `main`.

## Evidence, verification, and handoff

The superseded single-PR run already wrote `research/de-bayern-source-access.md`
(mixing Steps 1–6) on `main` and retained `de_bayern-access-2026-12-04-v1` in
the private [verification-evidence](https://github.com/RivRetrieve/verification-evidence)
repository. Follow `verification-evidence`'s own branch and intake conventions
during Step 1:

1. **Audit and verify Step 1 originals:** Inspect the existing `2026-12-04`
   Step 1 originals in `de_bayern-access-2026-12-04-v1` (checking archive
   intake receipts/manifests and confirming no `robots.txt`-forbidden paths
   were captured). Verify coverage of `robots.txt`, `/de/impressum`, the three
   `/de/fluesse/{abfluss,wasserstand,wassertemperatur}` map indexes,
   representative *Stammdaten*, read-only `/download`, and daily/sub-daily
   `/tabelle` samples across all three quantities (including confirming the
   `wassertemperatur` `/download` eligibility route), plus boundary witnesses
   for `dl != "2"`, `v="S"` (including its `/tabelle` header), `(virtuell)`,
   and cross-border gauges. Preserve existing retained originals without
   deleting or overwriting `de_bayern-access-2026-12-04-v1`; if anything is
   missing, unverified, or contradicted, recapture only those items into a new
   collection identity through archive intake.
2. **Reconcile the continuing private research record to Step 1 only:**
   Rewrite/trim `research/de-bayern-source-access.md` so it cleanly records
   verified Step 1 source, scope, access, verbatim terms, boundary witnesses,
   any contradictions with #876, material unknowns (stating which
   implementation or user claim each unknown affects), and open scope questions
   (lakes and springs) — removing premature Step 2–6 conclusions so later
   Efforts populate their own sections from verified work.
3. **Public handoff and tracker:** Post a concise, safe public summary of
   verified Step 1 outcomes on
   [#1219](https://github.com/RivRetrieve/RivRetrieve/issues/1219) (keeping
   private evidence out of public issues and this repository). Fetch the latest
   body of tracker [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
   before editing and ensure `de_bayern`'s line stays `- [ ] 🚧` with
   `port/de-bayern` and `#1219`.

Step 1 is complete when the retained Step 1 originals and reconciled private
research record substantiate every Step 1 source, access, terms, and scope
claim above (or record verified corrections, leaving Steps 2–4 leads cleanly
deferred) and the public handoff is posted on #1219. Stop at the Step 1
handoff; do not begin Steps 2–7.
