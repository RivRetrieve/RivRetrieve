# Italy (Lombardy): ARPA Lombardia Socrata hydrometric open data (`it_lombardia`) — source, scope and access

Establish Step 1 of the `it_lombardia` provider port: who measures and publishes
ARPA Lombardia hydrometric open data, which official `dati.lombardia.it` Socrata
datasets and station cohorts RivRetrieve will cover in v1, why `LiveStages` over
Socrata SODA with optional `X-App-Token` support is the adopted access route,
and under what mixed `CC0 1.0` and `IODL 2.0` licence, attribution, and
request-policy terms. Later Efforts build the station catalogue, series
semantics, retrieval behavior, provider integration, verification, and user
documentation on this boundary.

Verified completion of the Step 1 work below completes
[#1693](https://github.com/RivRetrieve/RivRetrieve/issues/1693), Step 1 of
[Program #1305](https://github.com/RivRetrieve/RivRetrieve/issues/1305)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access),
[Use a dedicated port branch](../../docs/maintenance/provider-ports.md#use-a-dedicated-port-branch),
[Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine),
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/it-lombardia` as the base branch for
all PRs in Steps 1–7 (**never `main`**). `port/it-lombardia` already exists on
GitHub (branched from `main` at `ca52cfcf2ee1ee7a1fe96406386056493d787f0a`);
reuse it. Keep all later port code strictly inside
`src/rivretrieve/_internal/providers/it_lombardia/`, tests, and docs (zero
shared-engine edits on `port/it-lombardia`). Step 1 itself makes **no provider
code, packaged catalogue, or user documentation changes in
`RivRetrieve/RivRetrieve`**; its deliverables are marking `#870` in progress
(`🚧`), retaining and verifying genuine manifest-bound Step 1 originals in
`RivRetrieve/verification-evidence`, authoring the single continuing private
research record `research/it-lombardia-source-access.md`, confirming or updating
the Program-level scope summary on `#1305`, and posting the safe public handoff
summary on `#1693` and completing that issue. Exploratory leads in `#1305` are
leads to verify against retained genuine responses, not adopted authority.

## Source and access

- **Publisher and portal:** **ARPA Lombardia — Servizio IdroNivoMeteoClima**
  (`https://www.arpalombardia.it/temi-ambientali/meteo-e-clima/`, contact
  `dati.idrometeo@arpalombardia.it`, attested directly in Socrata `/api/views/`
  metadata), publishing open hydrometric datasets on Regione Lombardia's
  official Socrata Open Data portal (`https://www.dati.lombardia.it/`).
- **Provider identity and working access kind:** `provider_id` is
  `it_lombardia`, `countries` is `("ITA",)`. Adopt a `ProviderPlugin` with
  **`LiveStages`** over HTTPS `GET` Socrata SODA REST endpoints
  (`/resource/<id>.json` and `/api/views/<id>.json`). Because the six historical
  tables total ~80M rows (~gigabytes uncompressed) alongside a 6-hourly live
  table, on-demand SoQL queries (`LiveStages`) rather than `BulkStore` are the
  adopted access kind.
- **Credentials and request pacing:**
  - Unauthenticated access is the default (`required_credentials=()`).
  - Declare optional Socrata app-token support via
    `optional_credentials=("IT_LOMBARDIA_APP_TOKEN",)` bound with
    `CredentialHeaderBinding("IT_LOMBARDIA_APP_TOKEN", "X-App-Token", ("https://www.dati.lombardia.it",))`
    and a two-tier `PublisherServicePolicy` (`anonymous` vs `keyed`, matching
    `us_usgs`). Official Socrata SODA policy places unauthenticated requests in
    an unpublished per-IP throttle pool (`HTTP 429`), whereas requests carrying
    an `X-App-Token` header use a dedicated application pool not hard-throttled
    under normal non-abusive use.
  - `https://www.dati.lombardia.it/robots.txt` (`HTTP 200`, probed
    `2026-12-30`; retain and verify in Step 1) declares `User-agent: *` with
    `Crawl-delay: 1` and does not disallow `/resource/` or `/api/views/`.
    Respect `Crawl-delay: 1` during Step 1 captures and as a baseline floor in
    later `PublisherServicePolicy` design unless Step 4 finds stricter limits.
- **Reachable Socrata SODA datasets (probed `2026-12-30`; retain and verify in
  Step 1):**
  - **Sensor catalogue (`nf78-nj6b`, *Stazioni Idro Nivo Meteorologiche*,
    updated `2026-10-21`):** `1,462` sensor rows across `9` typologies with
    native `EPSG:4326` (`lat`, `lng`, `location`), `UTM_Nord`/`UTM_Est`,
    `Quota`, `Provincia`, `DataStart`, `DataStop`, `Storico`, and `Note`.
    Contains `86` `Livello Idrometrico` (`cm`: `80` `storico='N'`, `6`
    `storico='S'`) and `35` `Portata fiume` (`m3/s`: `35` `storico='N'`, all
    co-located at active stage stations). Note that `nf78-nj6b.datastart` lists
    `2026-01-01` for all `35` discharge sensors and `2025-01-01` for most active
    stage sensors even where multi-decade archive rows exist.
  - **Validated historical stage (`cm`, semiannual updates, updated
    `2026-05-06`, columns `idsensore`, `data`, `valore`, `stato`):**
    1. `xubc-puka` (*Livello idrometrico fino al 2010*): `9,085,510` rows, `42`
       sensors, earliest `1998-01-01T00:00:00`.
    2. `gsyu-uxt3` (*Livello idrometrico dal 2011 al 2020*): `29,580,299` rows.
    3. `3e8b-w7ay` (*Livello idrometrico dal 2021*): `14,625,945` rows, `72`
       sensors (all `72` matched `nf78-nj6b` active stage sensors on
       `2026-12-30`), latest `2025-01-01T00:00:00`. (Descriptions of
       `gsyu-uxt3` and `3e8b-w7ay` contain copy-pasted `"fino al 31 dicembre
       2010"` wording despite holding 2011–2020 and 2021–2025 rows.)
  - **Validated historical discharge (`m³/s`, semiannual updates, updated
    `2026-10-20`, columns `idsensore`, `data`, `valore`, `stato`):**
    1. `3iu8-z7xf` (*Portate fino al 2010*): `3,400,049` rows, `16` sensors,
       `1998-01-01T00:00:00` to `2010-12-31T23:50:00`.
    2. `rdbp-83r6` (*Portate dal 2011 al 2020*): `14,669,359` rows, `32`
       sensors, `2011-01-01T00:00:00` to `2020-12-31T23:55:00`.
    3. `ujnt-2rtf` (*Portate dal 2021*): `8,896,935` rows, `35` sensors,
       `2021-01-01T00:00:00` to `2026-01-01T00:00:00` — exact 1-to-1 match with
       `nf78-nj6b`'s `35` `Portata fiume` sensors.
  - **Operational live feed (`647i-nhxk`, *Dati sensori meteo*, updated every
    6 hours, columns `idsensore`, `data`, `valore`, `idoperatore`, `stato`):**
    Although its description states *"nel mese in corso"*, probes on
    `2026-12-30` showed a ~7-month rolling window (`2026-05-31T00:10:00` to
    `2026-12-30`) covering all active stage and discharge sensors, including the
    `8` active stage sensors (`1`, `3`, `6`, `15`, `16`, `17448`, `19881`,
    `8034`) absent from `3e8b-w7ay`.
  - All seven observation datasets state in Italian that timestamps are `"ora
    solare"` (UTC+1 standard time) and period-ending; formal temporal and status
    semantics (`stato` `"1"`/`"2"` vs `"VA"`, `idoperatore`) are established in
    Step 3 (`#1695`).

## Licence, terms, and attribution

Admitted datasets carry two permissive open licences, both authorizing free
commercial and non-commercial reuse and redistribution:

- **CC0 1.0 (`CC0_10` — `Creative Commons 1.0 Universal (Public Domain
  Dedication)`, `termsLink`
  `http://creativecommons.org/publicdomain/zero/1.0/legalcode`):** declared in
  `/api/views/<id>.json` for `nf78-nj6b`, `xubc-puka`, `gsyu-uxt3`,
  `3e8b-w7ay`, and `647i-nhxk`.
- **Italian Open Data License 2.0 (`IODL`, `termsLink`
  `http://www.dati.gov.it/iodl/2.0/`, official AgID legal text at
  `https://www.dati.gov.it/content/italian-open-data-license-v20`):** declared
  in `/api/views/<id>.json` for `3iu8-z7xf`, `rdbp-83r6`, and `ujnt-2rtf`.
  Grants a free, worldwide, perpetual, irrevocable, non-exclusive licence to
  reproduce, redistribute, extract, reuse, and create derivatives on condition
  of attributing the source and licensor (`ARPA Lombardia`), including a copy or
  link to the licence where possible, and not implying official status or
  licensor endorsement.

Retain raw recordings of all `/api/views/<id>.json` payloads, `robots.txt`, and
the official IODL 2.0 legal page so later `provider.json` `SourceStatement`
entries satisfy `verified_public_recording` `exact_text` parity verbatim in the
publisher's original language (never translations, paraphrases, or
RivRetrieve-authored notes). **No external agency correspondence is required or
authorized in Step 1.**

## Settled v1 scope and exclusions

### In-scope v1 datasets, quantities, and station cohort
- **Stage (`Livello Idrometrico`, native `cm`) and discharge (`Portata fiume`,
  native `m³/s`)** across all six validated historical Socrata tables
  (`xubc-puka`, `gsyu-uxt3`, `3e8b-w7ay`; `3iu8-z7xf`, `rdbp-83r6`, `ujnt-2rtf`)
  plus the rolling live table (`647i-nhxk`).
- **Upstream archive-to-live gap accepted honestly:** As of `2026-12-30`, there
  is an upstream gap between the semiannual validated archives (`3e8b-w7ay`
  ending `2025-01-01`; `ujnt-2rtf` ending `2026-01-01`) and rolling live
  `647i-nhxk` (`2026-05-31`..present). Both validated archives and `647i-nhxk`
  remain in v1 with this upstream gap documented honestly; whether validated and
  live feeds are exposed as distinct series/variants is settled in Step 3
  (`#1695`).
- **Station cohort (`80` active `storico='N'` hydrometric stations in
  `nf78-nj6b`):** Keep all `80` active hydrometric stations (`80` stage, `35`
  discharge), including:
  - `~11–13` lake-level gauges published under `Livello Idrometrico` (avoiding
    brittle name-based exclusion because `nf78-nj6b` has no waterbody-type
    field, matching `it_piemonte`'s precedent);
  - cross-border Po-basin stations published by ARPA Lombardia (matching
    `it_piemonte` and `it_arpae` precedents).

### Confirmed v1 exclusions and deferrals
- **Continuous river water temperature:** Confirmed absent across all `62` ARPA
  Lombardia datasets on `dati.lombardia.it` and all `1,462` sensors in
  `nf78-nj6b` (`309` `Temperatura` rows are air temperature only).
- **Meteorological sensors in `nf78-nj6b`:** Precipitation, air temperature,
  relative humidity, wind speed/direction, global radiation, and snow depth.
- **`6` zero-data retired (`storico='S'`) stage entries in `nf78-nj6b`** (`92`,
  `98`, `104`, `106`, `109`, `9086`): live probes confirmed zero rows across
  `xubc-puka`, `gsyu-uxt3`, `3e8b-w7ay`, and `647i-nhxk`. Record them in
  `RivRetrieve/verification-evidence` and exclude them from the v1 catalogue.
- **`6` uncatalogued retired predecessor stage sensor IDs in `xubc-puka`**
  (`8113`, `8117`, `8142`, `8153`, `8177`, `8381`, plus any similar uncatalogued
  IDs verified in `gsyu-uxt3`): absent from `nf78-nj6b` (several referenced only
  in free-text `nf78-nj6b.note`, e.g., `3062` continues `8113`, `22029`
  continues `8153` with modified datum, and `3092` continues `14021` with the
  same datum). Record them in `RivRetrieve/verification-evidence` without
  synthesizing uncatalogued stations in v1.
- **Frozen water-quality grab-sample datasets (`9zzw-tkky`, `ixjj-e763`):** Last
  updated `2021-06-11`, separate station registry, spot/analytical water-quality
  samples rather than continuous hydrometry.
- **Non-Socrata routes:** Any manual web request forms or portals on
  `arpalombardia.it`.

## Established repository and border-overlap facts carried forward

- Comparison of the `86` `nf78-nj6b` hydrometric stations against packaged
  `stations.parquet` catalogues on `main` (`ca52cfcf`) found:
  - **`it_piemonte`:** `1` cross-border pair within `2 km` — `891` *ISOLA
    S.ANTONIO SS 211* (`AL`, `0.06 km` from `PIE-006087-700`).
  - **`it_arpae`:** `4` Po mainstem stations within `2 km` (`8` rows across
    station/fidupo entries) — `815` *Arena Po Spessa* (`0.01 km`), `887`
    *Cremona SP 10* (`0.03 km`), `849` *Borgoforte SS 12* (`0.26 km`), `816`
    *Sermide e Felonica SP 91* (`0.27 km`).
  - **`it_bolzano`:** `0` pairs within `2 km`.
  - **`ch_foen`:** `2` lake/outflow stations within `2 km` — `1079` *Sesto
    Calende alzaia* (`0.87 km` from `8014`) and `870` *Como viale Geno*
    (`1.01 km` from `7969`).
  - All active ARPA Lombardia-published stations remain in v1 per the settled
    cohort decision above; record this overlap table in the private research
    record and document it for users in Step 7 (`#1699`).

## Step 1 deliverables and evidence of success

1. **Keep tracker `#870` current:** Fetch the latest body of
   [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) immediately
   before editing and update only the `it_lombardia` line in place from `- [ ]`
   to `- [ ] 🚧`, appending `*(in progress on port/it-lombardia, #1305)*`.
2. **Retain and verify genuine Step 1 source evidence:** Acquire, manifest, and
   publish genuine Step 1 source recordings with receipts in
   `RivRetrieve/verification-evidence`, validated per the `verification-evidence`
   README (`archive validate` plus an independent `archive fetch` SHA-256
   byte-parity check to a fresh directory outside source checkouts, deleting
   temporary staging directories afterward), covering:
   - `https://www.dati.lombardia.it/robots.txt`;
   - Socrata `/api/views/<id>.json` metadata for all `8` admitted datasets
     (`nf78-nj6b`, `xubc-puka`, `gsyu-uxt3`, `3e8b-w7ay`, `3iu8-z7xf`,
     `rdbp-83r6`, `ujnt-2rtf`, `647i-nhxk`) plus `9zzw-tkky` and `ixjj-e763` as
     exclusion witnesses;
   - official IODL 2.0 legal text
     (`https://www.dati.gov.it/content/italian-open-data-license-v20`),
     CC0 1.0 legalcode
     (`https://creativecommons.org/publicdomain/zero/1.0/legalcode`), any
     `dati.lombardia.it` portal-level legal/terms page if published, and the
     official Socrata SODA app-token/throttling documentation page (so Steps
     4–5 have verifiable `PublisherServicePolicy` evidence URLs);
   - EU Socrata catalog search witnesses
     (`https://api.eu.socrata.com/api/catalog/v1?domains=www.dati.lombardia.it&only=datasets&q=ARPA&limit=100`,
     plus `q=portata` and `q=idrometrico`) documenting the full ARPA Lombardia
     open-data catalog and confirming the absence of continuous river
     water-temperature datasets;
   - full `nf78-nj6b` sensor catalogue JSON (`$limit=50000`);
   - lightweight genuine observation samples and date-span / sensor-inventory
     SoQL probes (preserving response headers including `X-SODA2-*`) across
     `xubc-puka`, `gsyu-uxt3`, `3e8b-w7ay`, `3iu8-z7xf`, `rdbp-83r6`,
     `ujnt-2rtf`, and `647i-nhxk`, confirming:
     - exact `min(data)`/`max(data)` date ranges and sensor counts across all
       six historical tables (`xubc-puka`, `gsyu-uxt3`, `3e8b-w7ay`,
       `3iu8-z7xf`, `rdbp-83r6`, `ujnt-2rtf`) reconciled against `nf78-nj6b`
       for any uncatalogued legacy sensor IDs beyond `xubc-puka`'s `6`,
     - 1-to-1 match of historical discharge sensors (`3iu8-z7xf`, `rdbp-83r6`,
       `ujnt-2rtf`) with `nf78-nj6b` `Portata fiume`,
     - zero-row status of the `6` `storico='S'` sensors across all observation
       tables,
     - presence of the `8` active stage sensors absent from `3e8b-w7ay` inside
       `647i-nhxk`,
     - representative stage and discharge rows showing archive (`stato`
       `"1"`/`"2"`) vs live (`stato="VA"`, `idoperatore="1"`) schemas.
   - If live row counts or end dates advance on a later semiannual or 6-hourly
     refresh under the same open terms, record the actual retained values and
     note the delta against `2026-12-30`; pause and escalate to the maintainer
     only on a material contradiction (such as a restrictive licence change,
     withdrawn dataset, or newly mandatory authentication).
3. **Create the single continuing private research record:** Confirm no prior
   `it_lombardia` research record exists in `RivRetrieve/verification-evidence`
   (or extend it if one does), then author
   `research/it-lombardia-source-access.md` strictly scoped to Step 1: verified
   publisher and access facts, `LiveStages` and optional `IT_LOMBARDIA_APP_TOKEN`
   (`X-App-Token`) / `robots.txt` (`Crawl-delay: 1`) rationale, settled v1 scope
   and exclusions, verbatim `CC0 1.0` and `IODL 2.0` excerpts verified
   byte-exact against retained `.body` files, dated live checks, sensor-cohort
   and border-overlap verification, and material unknowns carried forward to
   Steps 2–4 (explaining which implementation or user claim each unknown
   affects). Later Efforts extend this same file rather than creating parallel
   records.
4. **Public handoff:** Only after Deliverables 2–3 are published and merged in
   `RivRetrieve/verification-evidence` and substantiate every adopted Step 1
   claim:
   - append a concise Program-level update on
     [#1305](https://github.com/RivRetrieve/RivRetrieve/issues/1305) confirming
     Step 1 evidence retention and noting any material delta from `2026-12-30`;
   - post a concise, safe public handoff summary on
     [#1693](https://github.com/RivRetrieve/RivRetrieve/issues/1693) (keeping
     private originals out of public issues and this repository), close out
     `#1693`, and confirm `#870` remains `- [ ] 🚧` (not ticked until Step 8
     merges into `main`).

## Material unknowns carried forward (out of Step 1 implementation scope)

- **Step 2 (`#1694`):** Reconciling `nf78-nj6b` fields (`Quota`, `UTM_Nord`/
  `UTM_Est`, `lat`/`lng`, inaccurate `DataStart`, sensor-continuation `Note`
  entries `3092`/`22029`/`3062`), verifying `gsyu-uxt3` vs `nf78-nj6b` sensor
  coverage, deciding how the mixed `CC0 1.0` + `IODL 2.0` dataset licences and
  `ARPA Lombardia` attribution map onto `provider.json` (`provider.license`,
  `provider.citation`, and `SourceStatement(kind="terms")` without triggering
  single-issuer `verified_source_terms` conflicts or inventing combined text),
  Format v4 catalogue artifacts, and
  `declarations/it_lombardia/station_metadata.json`.
- **Step 3 (`#1695`):** Whether validated historical archives (`stato`
  `"1"`/`"2"`) and live `647i-nhxk` (`stato="VA"`, `idoperatore`) should be
  modeled as distinct series/variants or annotations, exact meaning of all
  `stato` and `idoperatore` codes, `"ora solare"` (UTC+1) period-ending
  timestamp conversion, 5-min vs 10-min cadence shifts, vertical reference/datum
  for stage (*zero idrometrico convenzionale*), negative stage handling
  (observed `-110 cm`, `-64 cm`), and missing-value/sentinel encodings.
- **Step 4 (`#1696`):** Multi-table SoQL routing across the six historical
  tables and rolling `647i-nhxk`, boundary deduplication when future semiannual
  uploads overlap `647i-nhxk`, SoQL pagination (`$limit`/`$offset`/`$order`),
  two-tier `PublisherServicePolicy` (`anonymous` vs `keyed` with
  `IT_LOMBARDIA_APP_TOKEN`), and `HTTP 429`/empty/error semantics.

Step 1 is complete when the manifest-bound Step 1 originals (Deliverable 2) and
continuing private research record `research/it-lombardia-source-access.md` in
`RivRetrieve/verification-evidence` substantiate every adopted Step 1 source,
access, terms, and scope claim, `#870` is marked `- [ ] 🚧`, `#1305` reflects
any Step 1 evidence update, and the safe public handoff summary is posted and
`#1693` is marked closed. Stop at the Step 1 handoff; do not begin Steps 2–7.
