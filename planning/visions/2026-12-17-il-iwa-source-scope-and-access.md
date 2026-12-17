# Israel Water Authority (`il_iwa`): source, scope and access

Establish Step 1 of the `il_iwa` provider port: who measures and publishes
Israel's river hydrometric data, which stations and products RivRetrieve will
cover, which programmatic routes are permitted and reachable, and under what
terms and attribution. Later Efforts build the catalogue, series semantics,
retrieval behavior, integration, verification, and user documentation on this
boundary.

Verified completion of the Step 1 work below completes
[#1309](https://github.com/RivRetrieve/RivRetrieve/issues/1309), Step 1 of
[Program #382](https://github.com/RivRetrieve/RivRetrieve/issues/382) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access)
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/il-iwa` as the base branch for all
PRs in Steps 1–7 (**never `main`**). Step 1 itself makes **no provider code or
catalogue changes in `RivRetrieve/RivRetrieve`**; its deliverables are the
verified Step 1 originals and initial continuing private research record in
`RivRetrieve/verification-evidence`, the safe public handoff summary on `#1309`,
and keeping tracker `#870` current (marked `- [ ] 🚧` when Step 1 execution
starts). Earlier exploratory notes in `#382` (September 2026) and third-party
adapters such as `hydrodownloadR`'s `adapter_IL_IWA.R` are leads to re-verify
against genuine responses, not adopted authority.

## Source and access

- **Publisher and network:** Hydrological Service of the Government Authority
  for Water and Sewage (Israel Water Authority, *רשות המים / השירות ההידרולוגי*),
  publishing hydrometric station metadata and river observations on Israel's
  National Open Data Portal (`https://data.gov.il`).
- **Provider identity and working access kind:** `provider_id` is `il_iwa`.
  Adopt anonymous `LiveStages` (no credentials or API key) over `data.gov.il`'s
  CKAN Action API v3 (`https://data.gov.il/api/3/action/package_show` and
  `datastore_search`), confirming access behavior against retained genuine
  originals.
- **Request pacing:** Follow RivRetrieve's conservative shared default
  (`DEFAULT_SERVICE_POLICY`: `1.0 s` minimum interval, serial
  `max_in_flight=1`) for Step 1 probes and as the working provider policy unless
  verification uncovers a stricter published rate limit, `Retry-After` headers,
  or throttling.
- **Route access and `robots.txt` reconciliation (probed 2026-12-17; to be
  retained and verified in Step 1):**
  - `https://data.gov.il/api/3/action/` (`package_show`, `datastore_search`,
    `license_list`) returned `HTTP 200 OK` to programmatic clients and is the
    portal's programmatic CKAN Data API.
  - Direct CSV download URLs
    (`https://e.data.gov.il/dataset/.../download/*.csv`) and portal HTML pages
    (`https://data.gov.il/he/dataset/...`, `/he/terms-of-use`,
    `/en/terms-of-use`) returned **CloudFront `HTTP 403`** to automated
    non-browser HTTP clients, making direct bulk CSV downloads unusable for
    automated retrieval.
  - `https://data.gov.il/robots.txt` returned CKAN's default search-engine
    crawler rule (`User-Agent: *` / `Allow: /` / `Disallow: /api/`). Retain and
    document `robots.txt`, CKAN `help_show` API metadata (plus any accessible
    `data.gov.il` API help page or its `403` witness), and the CloudFront `403`
    witness on direct CSV downloads together in the private research record to
    substantiate why `LiveStages` over `/api/3/action/` is the intended
    programmatic route.
  - `#382` noted `datastore_search_sql` returning `HTTP 404`; Step 1 may confirm
    this witness while keeping all queries on `package_show` and
    `datastore_search`.

## Settled product and catalogue scope

### In-scope observation packages (admitted quantities only)

Include the three hydrometric river observation packages that share
`hydro_station` station identifiers and publish quantities admitted by
RivRetrieve's shared engine (`discharge`, `stage`, and `temperature` — never
volume). Source descriptions below ("daily mean", "instantaneous", "concurrent
stage") are working scope descriptions from portal notes and leads; formal
physical meaning and `PhysicalFacts` evidence are established independently in
Step 3 ([#1311](https://github.com/RivRetrieve/RivRetrieve/issues/1311)).

1. **`level_discharge`** (8 hydrological-year resources, Oct 1–Sep 30): daily
   mean **`discharge`** (`m³/s`, historical back to 1943; probed 2026-12-17
   still ending in hydrological year `2023/2024`, `2024-09-30`, 171,570 rows in
   the `2020 ואילך` resource).
2. **`hidrograph`** (4 hydrological-year resources): irregular event-based
   instantaneous **`discharge`** (`m³/s`) and **`stage`** (`רום המים`, `m`),
   probed 2026-12-17 still ending in hydrological year `2023/2024`
   (`2024-09-01`, 595,511 rows in `2019/2020 ואילך`). This is the source's only
   continuous/event river stage series and sub-daily discharge series; source
   qualifiers (`סוג נתון`, `סוג זרימה`, `סוג רשומה`) stay preserved for Step 3
   annotation design rather than collapsed.
3. **`maxdischarge_yearlyvolume`** (1 resource; 7,564 rows probed 2026-12-17,
   hydrological years `1921/1922`–`2023/2024`): water-year (Oct–Sep) annual peak
   instantaneous **`discharge`** (`m³/s`) and concurrent **`stage`** (`m`),
   following RivRetrieve's established `uk_nrfa` (`amax-flow` / `amax-stage`)
   precedent.

### Explicit exclusions

- **Daily volume (`נפח יומי`) and annual volume (`נפח שנתי`):** Excluded as
  published observation series because RivRetrieve's shared engine does not
  admit volume quantities. Daily volume may still be used in analysis as a
  consistency check on daily mean discharge in Steps 3 and 6.
- **`hisoricalmaxdischarge` *(sic)*:** Excluded as a redundant rounded subset of
  `maxdischarge_yearlyvolume` (confirm in Step 1 via a retained
  `datastore_search` witness that it adds no new observations beyond
  `maxdischarge_yearlyvolume`).
- **`max_discharge_recurrence_periods`:** Excluded (PDF-only derived
  return-period statistics, not observations).
- **Water-quality / chemistry grab-sample temperature:** Exclude both
  `qual_per_hydro_station` (433 chemistry-program grab samples across 32
  stations) and `jordan_hury_water_quality` (single unnumbered Mekorot
  chemistry site with irregular gaps and `1970-01-01` placeholder timestamps).
- **Springs:** Exclude `spring_discharge` and `spring_monthly_volume` (separate
  spring numbering absent from `hydro_station`, non-river spot/volume tables).
- **Lakes:** Exclude Lake Kinneret (`https-www-data-gov-il-dataset-682`) and
  Dead Sea (`https-www-data-gov-il-dataset-683`) standing-water level packages.

### Station catalogue boundary

- Retain the **full official `hydro_station` registry** in `stations` (459 rows
  probed 2026-12-17, up from 458 in `#382`) without RivRetrieve-side station
  curation — preserving inactive/historical stations and stations lacking
  coordinates honestly, matching `no_nve`, `pe_senamhi`, `at_ehyd`, and
  `si_arso`.
- Populate `station_products` **strictly** from verified station membership
  across the three in-scope observation packages (`level_discharge`,
  `hidrograph`, `maxdischarge_yearlyvolume`) so discovery never promises
  observations where none exist.
- **Reconciled `pyproj` fact:** `pyproj>=3.8.0` is already a runtime dependency
  on `main` (`pyproject.toml`), so `EPSG:2039` (Israeli Transverse Mercator) to
  `EPSG:4326` reprojection in Step 2 is no longer a cross-cutting blocker.

## Terms, attribution, and human browser gate

- **CKAN package metadata (probed 2026-12-17):** `hydro_station` declares
  `license_id="cc-by"` (`Creative Commons Attribution`,
  `http://www.opendefinition.org/licenses/cc-by`), whereas `level_discharge`,
  `hidrograph`, and `maxdischarge_yearlyvolume` declare
  `license_id="other-open"` (`Other (Open)` / `אחר (פתוח)`, `license_url=None`).
- **Mandatory Step 1 human browser gate:** Because
  `https://data.gov.il/he/terms-of-use` and `/en/terms-of-use` return CloudFront
  `HTTP 403` to automated clients, Step 1 cannot finalize reuse permissions or
  attribution text from CKAN's `other-open` label alone. Per
  [provider-ports.md](../../docs/maintenance/provider-ports.md#1-source-scope-and-access),
  **Thiago Nascimento must open `https://data.gov.il/he/terms-of-use` directly
  in a browser (preferring the authoritative Hebrew page, plus
  `https://data.gov.il/en/terms-of-use` alongside it if available) and supply an
  archivable page capture** (e.g., saved HTML/MHTML or text-searchable PDF with
  capture date and URL) for intake into `RivRetrieve/verification-evidence`
  before `#1309` can be marked complete. Record exact verbatim original-language
  excerpts (licence grant, attribution wording, dataset-override clauses, and
  disclaimers) so Step 2 can populate `SourceStatement.exact_text` against the
  retained recording without paraphrasing.
- **Pause/handoff protocol when an agent hits the human gate:** Complete all
  automated Step 1 API captures and draft the private research record first,
  update `#870` in place to note that Step 1 is waiting on Thiago's browser
  capture of the terms page, ask Thiago for the capture with the exact URLs and
  archivable format above, and stop without posting final Step 1 completion on
  `#1309` until the capture is received and archived.
- **Agency correspondence policy:** Do not contact the Israel Water Authority or
  `data.gov.il` unless the human browser capture leaves reuse permissions,
  redistribution, or attribution ambiguous. Never send external correspondence
  without explicit maintainer authorization.

## Known material unknowns to carry forward

Record each material unknown explicitly in the private research record together
with which implementation or user claim it affects, without guessing in Step 1:

- Exact reuse, redistribution, and citation wording governing `other-open`
  observation packages on `data.gov.il` (blocks Step 1 completion until captured
  via the human browser check above).
- Time zone and day definition for `level_discharge`, `hidrograph`, and
  `maxdischarge_yearlyvolume` (affects Step 3 `PhysicalFacts`, `rr.to_utc`, and
  Step 7 caveats).
- Vertical reference / datum of `רום המים` (`m`) in `hidrograph` and
  `maxdischarge_yearlyvolume` (affects Step 3 `vertical_reference` /
  `vertical_datum` and Step 7 documentation).
- Meaning of `0` vs `null` in `level_discharge` and `hidrograph`, and exact
  definitions of `hidrograph`'s `סוג נתון` (`מדודים`/`משוחזרים`),
  `סוג זרימה` (`גאות`/`תקין`), and `סוג רשומה` segment markers (affects Step 3
  annotations and Step 7 caveats).
- Station CRS confirmation (`EPSG:2039` is unstated in `hydro_station`'s schema
  and must be checked against coordinate plausibility and any official
  Water Authority documentation in Step 2) and whether `data.gov.il` triggers
  transient `HTTP 409` responses under live access (Step 4).

## Boundaries left to later Efforts

Do **not** expand Step 1 into later Efforts:

- **Step 2 ([#1310](https://github.com/RivRetrieve/RivRetrieve/issues/1310)):**
  Exhaustive station-product membership across all 13 resources of the 3
  in-scope packages, Hebrew column mapping, `EPSG:2039` -> `EPSG:4326`
  reprojection, missing-coordinate handling, catalogue builder, and approved
  packaged artifacts.
- **Step 3 ([#1311](https://github.com/RivRetrieve/RivRetrieve/issues/1311)):**
  `SourceIdentity` and `PhysicalFacts` definitions, `level_discharge`
  column-spelling variants (`מ''ק` vs `מטר קוב`), `hidrograph` `AnnotationSchema`
  and duplicate-timestamp handling, `maxdischarge_yearlyvolume` placeholder
  times (`00:00:00`) / two-digit year labels / notes annotations, and explicit
  unknown states.
- **Step 4 ([#1312](https://github.com/RivRetrieve/RivRetrieve/issues/1312)):**
  Dynamic `package_show` hydrological-year resource selection, `datastore_search`
  station filtering and pagination, window boundaries crossing resources,
  transient `HTTP 409` retry/rate-limit behavior, and empty-vs-failure
  semantics.
- **Steps 5–8 ([#1313](https://github.com/RivRetrieve/RivRetrieve/issues/1313)–[#1316](https://github.com/RivRetrieve/RivRetrieve/issues/1316)):**
  Provider integration, verification (including investigating the Caravan
  extension for Israel on Zenodo as a bounded observational comparison lead),
  user documentation (`docs/providers/il_iwa.md`), and Step 8 manual review by
  Thiago Nascimento before merging `port/il-iwa` into `main` and ticking `#870`.

## Evidence, verification, and handoff

No `il-iwa` record exists yet in the private
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
repository. Follow `verification-evidence`'s own branch and archive-intake
conventions during Step 1:

1. **Mark Step 1 in progress on tracker `#870` when execution starts:** Fetch
   the latest body of [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
   immediately before editing and change only `il_iwa`'s line from `- [ ]` to
   `- [ ] 🚧`, appending a short status note naming `port/il-iwa` and `#1309`
   per [provider-ports.md](../../docs/maintenance/provider-ports.md#keep-the-provider-ports-tracker-current)
   (and updating that status note if paused awaiting the human browser terms
   capture).
2. **Acquire and archive genuine Step 1 originals:** Capture and intake
   verified originals with receipts/manifests covering:
   - `https://data.gov.il/robots.txt`, `license_list`, and CKAN `help_show`
     metadata documenting `/api/3/action/` (plus any accessible `data.gov.il`
     API help page, or its CloudFront `403` witness if blocked);
   - `package_show` responses for the four in-scope packages (`hydro_station`,
     `level_discharge`, `hidrograph`, `maxdischarge_yearlyvolume`) plus
     boundary witnesses for all excluded packages (`hisoricalmaxdischarge`
     *(sic)*, `max_discharge_recurrence_periods`, `qual_per_hydro_station`,
     `jordan_hury_water_quality`, `spring_discharge`, `spring_monthly_volume`,
     Lake Kinneret `https-www-data-gov-il-dataset-682`, and Dead Sea
     `https-www-data-gov-il-dataset-683`);
   - small genuine `datastore_search` samples from `hydro_station`,
     `level_discharge`, `hidrograph`, and `maxdischarge_yearlyvolume`, plus a
     `datastore_search` witness for `hisoricalmaxdischarge` *(sic)* (confirming
     its subsetting relative to `maxdischarge_yearlyvolume`) and an optional
     `datastore_search_sql` `404` witness;
   - CloudFront `HTTP 403` witnesses for an `e.data.gov.il` CSV download URL
     and `https://data.gov.il/he/terms-of-use`;
   - the archivable human-captured verbatim `data.gov.il` terms-of-use page
     supplied by Thiago Nascimento.
3. **Create the single continuing private research record:** Author the
   continuing provider research record in `RivRetrieve/verification-evidence`
   following its existing `<provider>-source-access.md` naming convention (e.g.,
   `research/il-iwa-source-access.md`), strictly scoped to Step 1 (verified
   publisher/access facts, `robots.txt` vs CKAN API reconciliation, settled
   scope and exclusions, verbatim licence and attribution excerpts, dated live
   checks, contradictions with `#382`, and material unknowns with downstream
   impacts). Later Efforts extend this same file rather than creating parallel
   records.
4. **Public handoff:** Once the retained originals (including the human-captured
   terms) and private research record substantiate every claim above, post a
   concise, safe public handoff summary on
   [#1309](https://github.com/RivRetrieve/RivRetrieve/issues/1309) (keeping
   private evidence and raw originals out of public issues and this repository)
   and verify `#870` accurately reflects Step 1's status.

Step 1 is complete when the retained Step 1 originals (including the
human-captured `data.gov.il` terms page) and the continuing private research
record substantiate every source, access, terms, and scope claim above, `#870`
is current, and the safe public handoff is posted on `#1309`. Stop at the Step
1 handoff; do not begin Steps 2–7.
