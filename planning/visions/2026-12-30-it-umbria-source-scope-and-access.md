# Italy (Umbria): Regione Umbria Servizio Idrografico (`it_umbria`) — source, scope and access

Establish Step 1 of the `it_umbria` provider port: who measures and publishes
Regione Umbria *Servizio Idrografico* river hydrometric data, which official
CKAN open-data artifacts and station subsets RivRetrieve will cover in v1, why
`BulkStore` over the two daily historical ZIP archives is the adopted access
route, and under what licence, attribution, and request-policy terms. Later
Efforts build the station catalogue, series semantics, retrieval behavior,
provider integration, verification, and user documentation on this boundary.

Verified completion of the Step 1 work below completes
[#1668](https://github.com/RivRetrieve/RivRetrieve/issues/1668), Step 1 of
[Program #1602](https://github.com/RivRetrieve/RivRetrieve/issues/1602)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access),
[Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine),
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/it-umbria` as the base branch for
all PRs in Steps 1–7 (**never `main`**). `port/it-umbria` already exists on
GitHub (branched from `main` at `ca52cfcf2ee1ee7a1fe96406386056493d787f0a`);
reuse it. Keep all later port code strictly inside
`src/rivretrieve/_internal/providers/it_umbria/`, tests, and docs (zero
shared-engine edits on `port/it-umbria`). Step 1 itself makes **no provider
code, packaged catalogue, or user documentation changes in
`RivRetrieve/RivRetrieve`**; its deliverables are marking `#870` in progress
(`🚧`), retaining and verifying genuine manifest-bound Step 1 originals in
`RivRetrieve/verification-evidence`, authoring the single continuing private
research record `research/it-umbria-source-access.md`, posting the settled v1
scope on `#1602`, and posting the safe public handoff summary on `#1668`.
Exploratory leads in `#1602` are leads to verify against retained genuine
responses, not adopted authority.

## Source and access

- **Publisher and portal:** **Regione Umbria — Servizio Idrografico**
  (`https://servizioidrografico.regione.umbria.it/`, contact
  `idrografico@regione.umbria.it`; publisher identity, URL, and contact are
  attested directly in CKAN `package_show` metadata), publishing open
  hydrometric datasets on Regione Umbria's official CKAN v3 Open Data portal
  (`https://dati.regione.umbria.it/`).
- **Provider identity and working access kind:** `provider_id` is `it_umbria`,
  `countries` is `("ITA",)`. Adopt an anonymous `ProviderPlugin` with
  **`BulkStore`** (`required_credentials=()`, `optional_credentials=()`) over
  HTTPS `GET`, compiling the two whole-network daily `storico` ZIP archives
  through the shared streaming bulk-store pipeline (`compile_store_batches` /
  `certify_store_batches`), mirroring `cl_dga`'s two-ZIP bulk pattern.
- **Why CKAN `datastore_search` is not used:** Although CKAN sets
  `datastore_active: true` on both daily `storico` resources, live
  `datastore_search_sql` probes on `2026-12-30` proved both Datastore tables
  are stale/truncated remnants of earlier ingestions:
  - `portata-storico` (`81ac32fd-9a75-4c53-a37d-4b9d134af4e5`): frozen at
    `19,000` rows covering `1925–1988` for `1` station only (`45300` *Ponte
    Nuovo di Torgiano*).
  - `livello-storico` (`b709e02b-4bfb-4b4e-b186-5b01e54bba1b`): frozen at
    `554,180` rows covering `1988–2022` across `55` stations (missing
    `1985–1987`, `2023–2026`, and `2` stations present in the live ZIP).
  Direct ZIP downloads are the only complete, actively maintained source route.
- **Request pacing and `robots.txt` (probed `2026-12-30`; retain and verify in
  Step 1):**
  - `https://dati.regione.umbria.it/robots.txt` returns `HTTP 200` with
    `User-agent: *` and an empty `Disallow:` (no crawl restrictions), and the
    API returns `Access-Control-Allow-Origin: *`.
  - No numeric rate limit is published. Use polite pacing during Step 1 archive
    captures and adopt a polite RivRetrieve `PublisherServicePolicy` operating
    recommendation for bulk download (mirroring `cl_dga`) unless Step 4
    observes throttling or stricter published guidance.
- **Reachable CKAN v3 routes and formats (probed `2026-12-30`; retain and
  verify in Step 1):**
  - **CKAN package metadata (JSON):**
    `GET https://dati.regione.umbria.it/api/3/action/package_show?id=<slug>`
    and `package_search`.
  - **Admitted daily `storico` ZIP archives (both regenerated weekly on Mondays
    around `04:01Z–04:02Z`; observed `last_modified` `2026-12-28`):**
    1. `servizio-idrografico-dati-idrometro-portata-storico` →
       `rilevazioni_idrometro_portata_storico_dati_giornalieri.zip`
       (`3,517,014` bytes; single CSV member; `43` stations / `43` sensors;
       `1990-10-12` to `2026-12-12`, non-null through `2026-10-01`;
       `UNITA_MISURA="mc/s"`; `AVGDAY`, `MINDAY`, `MAXDAY`), accompanied by
       `tracciatorecord.csv`.
    2. `servizio-idrografico-dati-idrometro-livello-storico` →
       `rilevazioni_idrometro_livello_storico_dati_giornalieri.zip`
       (`4,107,308` bytes; single CSV member; `57` stations / `57` sensors,
       superset of all `43` discharge stations, before Step 2 non-river
       filtering; `1985-01-01` to `2026-12-12`, non-null through `2026-12-01`;
       `UNITA_MISURA="m"`; `AVGDAY`, `MINDAY`, `MAXDAY`), accompanied by
       `tracciatorecord.csv`.
  - **Companion station metadata lead for Step 2:** `sir_stazioni_meteo`
    (`Elenco Stazioni` CSV, `128` rows, `2021-09-06`; `Elenco Sensori` CSV,
    `576` rows, `2021-09-06`; `tracciato-record.csv`; plus `2022-12-19` KML and
    RDF). Every observation row also embeds `ID_STAZIONE`, `NOME_STAZIONE`,
    `COMUNE`, `LATITUDINE`, and `LONGITUDINE` (`EPSG:4326`). Live inspection
    showed one observation station (`913200` *Terria di Contra*, Ferentillo) is
    absent from the `2021-09-06` `Elenco Stazioni` CSV, so Step 2 must not drop
    observation stations missing from `sir_stazioni_meteo`.

## Licence, terms, and attribution

- CKAN package metadata for both admitted packages declares `isopen: true`,
  `license_id: "cc-by"`, `license_title: "Creative Commons Attribuzione"`, and
  resource-level AgID controlled-vocabulary URI
  `https://w3id.org/italia/controlled-vocabulary/licences/A21_CCBY40`
  (**CC BY 4.0**).
- The portal's official legal notice at
  `https://dati.regione.umbria.it/notelegali/` (updated `2022-10-13`) states in
  Italian that, unless otherwise specified, data published on the portal are
  released under **CC-BY 4.0**
  (`https://creativecommons.org/licenses/by/4.0/legalcode.it`), authorizing
  free commercial and non-commercial redistribution and reuse provided the
  source is cited and, where possible, the original page URL is linked.
- Retain raw recordings of `https://dati.regione.umbria.it/notelegali/`, the
  CKAN `package_show` JSONs, and `https://dati.regione.umbria.it/robots.txt` so
  later `provider.json` `SourceStatement` entries satisfy
  `verified_public_recording` `exact_text` parity verbatim in Italian. Never
  put translations, paraphrases, or RivRetrieve-authored notes in `exact_text`.
- **No external agency correspondence is required or authorized** in Step 1.

## Settled v1 scope and exclusions

### In-scope v1 artifacts and quantities
- **Daily river discharge (published unit `mc/s`) and daily river stage
  (published unit `m`)** from the two daily `storico` ZIP archives (`AVGDAY`,
  `MINDAY`, `MAXDAY`), totaling `~7.6 MB` compressed. Formal quantity, unit
  (`mc/s` → `m³/s`, `m`), statistic, and temporal admission are established in
  Step 3 (`#1670`).
- **River gauging stations only:** Step 2 (`#1669`) will audit the `57`
  stations in `livello-storico` (which include all `43` discharge stations)
  station-by-station to retain river gauges and exclude verified non-river
  sites.

### Confirmed v1 exclusions and deferrals
- **`anno_corrente` daily CSVs**
  (`servizio-idrografico-dati-idrometro-portata-anno-corrente`,
  `servizio-idrografico-dati-idrometro-livello-anno-corrente`): **excluded in
  v1.** Live checks on `2026-12-21` (`#1602`) and `2026-12-28` (`2026-12-30`
  probe) confirmed `storico` and `anno_corrente` are regenerated 10 seconds
  apart in the same Monday batch (`04:01Z–04:02Z`) and `anno_corrente` is a
  100% strict subset of `storico` (`0` extra `(station, sensor, date)` keys and
  `0` value differences). Using only the two `storico` ZIPs avoids cross-file
  overlap stitching and matches `cl_dga` / `ca_eccc` / `cz_chmi` precedents;
  revisit in a follow-up only if Regione Umbria's batch ever stops copying the
  current year into `storico`.
- **Monthly (`AVGMONTH`/`MINMONTH`/`MAXMONTH`) and annual
  (`AVGYEAR`/`MINYEAR`/`MAXYEAR`) CSVs:** **excluded in v1.** These are sibling
  resources inside the same two `storico` CKAN packages
  (`_dati_mensili.csv` ~`2.3–2.5 MB`, `_dati_annuali.csv` ~`216–235 KB`). Live
  probes on `2026-12-30` confirmed both monthly and annual CSVs cover the exact
  same `43`/`57` stations and identical `1990`/`1985`–`2026` year spans as the
  daily ZIPs, adding no extra historical reach or stations.
- **River water temperature:** **confirmed absent on CKAN.** Searches for
  `idrografico`, `termometro`, and `temperatura acqua` found only air
  temperature (`sir_termometro_aria_*`), and `Elenco Sensori` lists only one
  `Termometro acqua` sensor (`39819` at `74200` *Polvese 1*, on Isola Polvese
  in Lake Trasimeno) with no CKAN observation dataset.
- **Meteorological CKAN packages and non-hydrometric stations:**
  `sir_precipitazioni_*`, `sir_termometro_aria_*`, and meteorological-only
  stations in `sir_stazioni_meteo`.
- **Non-river hydrometric stations mixed into `livello-storico`:** At least
  five stage-only stations are non-river sites — Lake Trasimeno gauges
  (`74200` *Polvese 1*, `75000` *S.Savino*, `485300` *Monte del Lago*),
  hydroelectric canal (`151800` *Canale Medio Nera*), and flood-retention basin
  (`407200` *Cassa Molino di Bagni*) — to be formally verified and excluded
  during Step 2's station-by-station audit (`#1669`).
- **Non-CKAN routes and stale Datastore remnant:** Any non-CKAN portal web
  forms (e.g., sub-daily feeds) or historical PDF *Annali* on
  `servizioidrografico.regione.umbria.it` (deferred to future follow-ups), and
  the frozen `1925–1988` single-station CKAN Datastore table.

## Established repository and data facts carried forward

- **Border overlap with `it_sir`:** Verified `0` duplicate stations against
  `it_sir`'s `223` packaged stations on `main` (`#361` already excluded
  `REG-UMB` partner gauges; the closest cross-border pair is `1.93 km` apart:
  Umbria `451200` *Ponte Tresa* vs. Tuscany `TOS03004505`).
- **Exact duplicate rows inside publisher CSVs (zero conflicts):** Both daily
  `storico` CSVs contain duplicate `(ID_STAZIONE, ID_SENSORE_DETTAGLIO, date)`
  rows (`portata-storico`: `597,786` rows → `443,627` unique keys, `149,321`
  duplicated keys; `livello-storico`: `659,388` rows → `655,649` unique keys,
  `2,113` duplicated keys). Live inspection on `2026-12-30` confirmed **100% of
  duplicates are exact identical copies** (`0` conflicting numeric values and
  `0` `NA`-vs-value clashes). Deduplication and `SourceUnitCount` certification
  accounting are resolved in Steps 3–4 (`#1670`, `#1671`).

## Step 1 deliverables and evidence of success

1. **Keep tracker `#870` current:** Fetch the latest body of
   [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) immediately
   before editing and update only the `it_umbria` line in place from `- [ ]` to
   `- [ ] 🚧`, noting `*(in progress on port/it-umbria, #1602)*`.
2. **Retain and verify genuine Step 1 source evidence:** Acquire, manifest,
   and publish genuine Step 1 source recordings with receipts in
   `RivRetrieve/verification-evidence`, validated per the
   `verification-evidence` README (`archive validate` plus an independent
   `archive fetch` SHA-256 byte-parity check to a fresh directory outside
   source checkouts, deleting temporary staging directories afterward),
   covering:
   - `https://dati.regione.umbria.it/robots.txt`;
   - verbatim Italian legal notice
     `https://dati.regione.umbria.it/notelegali/`;
   - CKAN `package_show` JSONs for
     `servizio-idrografico-dati-idrometro-portata-storico`,
     `servizio-idrografico-dati-idrometro-livello-storico`,
     `servizio-idrografico-dati-idrometro-portata-anno-corrente`,
     `servizio-idrografico-dati-idrometro-livello-anno-corrente`, and
     `sir_stazioni_meteo`;
   - CKAN `package_search` witnesses (`q=idrografico`, `q=termometro`,
     `q=temperatura+acqua`) establishing the full Servizio Idrografico catalog
     and absence of river water-temperature datasets;
   - `tracciatorecord.csv` for both `portata-storico` and `livello-storico`,
     plus `sir_stazioni_meteo` `Elenco Stazioni`, `Elenco Sensori`, and
     `tracciato-record.csv`;
   - genuine observation archive captures for the two admitted daily `storico`
     ZIPs, plus the sibling `storico` monthly and annual CSVs (confirming no
     extra stations or pre-`1990`/`1985` historical reach) and the
     `anno_corrente` daily CSVs (confirming the strict-subset relationship and
     zero value differences);
   - lightweight CKAN Datastore defect witnesses for **both** daily `storico`
     resources via `datastore_search_sql` (`COUNT(*)`,
     `COUNT(DISTINCT "ID_STAZIONE")`, `MIN("ID_STAZIONE")`,
     `MAX("ID_STAZIONE")`, `MIN("ANNO")`, `MAX("ANNO")` on
     `81ac32fd-9a75-4c53-a37d-4b9d134af4e5` and
     `b709e02b-4bfb-4b4e-b186-5b01e54bba1b`), proving the `19,000`-row /
     `1925–1988` single-station (`45300`) truncation on discharge and the
     `2022` freeze (`55` stations, `1988–2022`) on stage.
   - If live row counts or end dates advance on a later Monday refresh under
     the same open terms, record the actual retained counts and note the delta
     against `2026-12-30`; pause and escalate to the maintainer only on a
     material contradiction (such as restrictive licence changes, newly
     diverging `anno_corrente` dates absent from `storico`, or conflicting
     numeric values among duplicate rows).
3. **Create the single continuing private research record:** Confirm no prior
   `it_umbria` research record exists in `RivRetrieve/verification-evidence`
   (or extend it if one does), then author
   `research/it-umbria-source-access.md` strictly scoped to Step 1: verified
   publisher and access facts, `robots.txt`, settled v1 scope and exclusions,
   verbatim Italian licence/attribution excerpts verified byte-exact against
   retained `.body` files, dated live checks, exact-duplicate and
   `anno_corrente` subset findings, `it_sir` border-overlap verification, and
   material unknowns carried forward to Steps 2–4 (explaining which
   implementation or user claim each material unknown affects). Later Efforts
   extend this same file rather than creating parallel records.
4. **Public handoff:** Only after Deliverables 2–3 are published and merged in
   `RivRetrieve/verification-evidence` and substantiate every adopted Step 1
   claim:
   - append a concise Program-level scope update comment on
     [#1602](https://github.com/RivRetrieve/RivRetrieve/issues/1602);
   - post a concise, safe public handoff summary on
     [#1668](https://github.com/RivRetrieve/RivRetrieve/issues/1668) (keeping
     private originals out of public issues and this repository), close
     `#1668`, and confirm `#870` remains `- [ ] 🚧` (not ticked until Step 8
     merges into `main`).

## Material unknowns carried forward (out of Step 1 implementation scope)

- **Step 2 (`#1669`):** Station-by-station river vs. non-river audit across all
  `57` hydrometric stations (including Trasimeno-rim and tributary gauges and
  checking whether any station is operated by a partner entity rather than
  Regione Umbria), reconciliation of `sir_stazioni_meteo` CSV/KML/RDF with
  embedded row coordinates (including `913200` *Terria di Contra*), Format v4
  catalogue build, and `declarations/it_umbria/station_metadata.json`.
- **Step 3 (`#1670`):** `AVGDAY`/`MINDAY`/`MAXDAY` series and `variant`
  semantics, vertical reference/datum for stage (`m`), daily boundary and time
  zone (`Europe/Rome` vs. `SOURCE_SILENT`), `ID_TIPOLOGIA_SENSORE` code
  meanings, and `NA` missing-value encoding.
- **Step 4 (`#1671`):** `BulkStore` download URL resolution (static resource
  URL vs. CKAN `package_show` lookup), exact-duplicate deduplication and
  `SourceUnitCount` certification accounting, conflict-failure rules, and
  handling of any future calendar-year rollover behavior in `storico`.

Step 1 is complete when the manifest-bound Step 1 originals (Deliverable 2) and
continuing private research record `research/it-umbria-source-access.md` in
`RivRetrieve/verification-evidence` substantiate every adopted Step 1 source,
access, terms, and scope claim, `#870` is marked `- [ ] 🚧`, `#1602` carries
the Program-level scope update, and the safe public handoff summary is posted
and `#1668` is closed. Stop at the Step 1 handoff; do not begin Steps 2–7.
