# Italy (Tuscany): Regione Toscana SIR (`it_sir`) — source, scope and access

Establish Step 1 of the `it_sir` provider port: who measures and publishes
Regione Toscana's SIR (*Settore Idrologico e Geologico Regionale*) river
hydrometric archive, which archive products and station subsets RivRetrieve
will cover in v1, which programmatic routes, encodings, and error/empty
behaviors are reachable, and under what licence, attribution, and fair-use
terms. Later Efforts build the station catalogue, series semantics, retrieval
behavior, provider integration, verification, and user documentation on this
boundary.

Verified completion of the Step 1 work below completes
[#1514](https://github.com/RivRetrieve/RivRetrieve/issues/1514), Step 1 of
[Program #361](https://github.com/RivRetrieve/RivRetrieve/issues/361) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access)
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/it-sir` as the base branch for all
PRs in Steps 1–7 (**never `main`**). `port/it-sir` already exists on GitHub
(branched from `main`); reuse it. Step 1 itself makes **no provider code,
packaged catalogue, or user documentation changes in `RivRetrieve/RivRetrieve`**;
its deliverables are the verified Step 1 originals and initial continuing
private research record in `RivRetrieve/verification-evidence`, keeping tracker
`#870` current (marked `- [ ] 🚧` when Step 1 execution starts), recording the
Program-level scope update on `#361`, and posting the safe public handoff
summary on `#1514`. Exploratory notes in `#361` (legacy PR #102 and the
`2026-09-23` live notes) are leads to re-verify against retained genuine
responses, not adopted authority.

## Source and access

- **Publisher and network:** **Settore Idrologico e Geologico Regionale (SIR) —
  Regione Toscana** (*Servizio Idrologico Regionale*, *Direzione Difesa del
  Suolo e Protezione Civile*, Via L.L. Zamenhof 1, 56127 Pisa,
  `servizio.idrol.geologico@regione.toscana.it`). SIR operates Tuscany's
  regional hydrometeorological monitoring network as the regional successor to
  the national SIMN Pisa office transferred in 2002 under DPCM 24 July 2002.
- **Provider identity and working access kind:** `provider_id` is `it_sir`.
  Adopt an anonymous `ProviderDeclaration` with `LiveStages`
  (`required_credentials=()`, `optional_credentials=()`) over HTTPS `GET`
  against `www.sir.toscana.it` and `geo.sir.toscana.it`. Confirm access
  behavior against retained genuine originals.
- **Request pacing and `robots.txt` (probed `2026-12-21`; retain and verify in
  Step 1):**
  - Neither `https://www.sir.toscana.it/robots.txt` (returns an `HTTP 200`
    HTML error page) nor `https://geo.sir.toscana.it/robots.txt` (`HTTP 301`
    redirect to `/geoserver/web`) publishes crawler restrictions.
  - Neither `https://www.sir.toscana.it/licenze` nor the inspected portal pages
    publish a numeric request rate limit. Use polite serial pacing (`>= 1.2 s`
    minimum interval, `User-Agent: RivRetrieve`) for Step 1 archive captures
    and RivRetrieve's conservative `DEFAULT_SERVICE_POLICY` (`1.0 s` minimum
    interval, serial `max_in_flight=1`) as the working baseline for Step 5
    unless Step 4 observes throttling or stricter published guidance.
- **Reachable routes, formats, and boundary behaviors (probed `2026-12-21`;
  retain and verify in Step 1):**
  - **Historical archive station inventory:**
    `GET https://www.sir.toscana.it/open_layers/ajax_stations.php?bbox=8.5,42.2,13.5,44.6&zoom=8&types=idro`
    (with optional `models=sir`, `models=auto`, `models=trad` filters) returns
    JSON (`304` `TOS*` hydrometric stations as of `2026-12-21`) with native
    WGS84 coordinates, `manager`, `hysto` flag, and HTML station descriptions
    (municipality, province, river, elevation, sensor list). Note that the full
    and traditional JSON payloads contain Latin-1 / Windows-1252 bytes (e.g.,
    `0xf2` for `ò`) despite `Content-Type: application/json`; retain raw bytes
    faithfully without re-encoding.
  - **Enriching GeoServer WFS layers (`https://geo.sir.toscana.it/geoserver/geo/ows`,
    `service=WFS&version=1.0.0`):**
    - `GetCapabilities` lists available layers.
    - `geo:cf_idrometri` (`outputFormat=application/json`, `EPSG:3003`, `204`
      active features) provides `id_stazione`, `nome`, `comune`, `provincia`,
      `zero_idrometrico`, `quota`, `gc`, and `zona`.
    - `geo:cf_bacini_sottesi_2022` (`162` sub-catchment polygons) provides
      `id_stazion` and `sup_kmq` (drainage area in km²) for Step 2 metadata.
  - **Companion active station listing (from `#361` / legacy PR #102):**
    `GET https://www.sir.toscana.it/monitoraggio/stazioni.php?type=idro`
    (`194` `TOS*` IDs in embedded JS arrays).
  - **Archive CSV downloads (whole record per station and product):**
    `GET https://www.sir.toscana.it/archivio/download.php?IDST={idro_p|idro_l|idro_h12}&IDS={station}`
    returns `text/csv` using `;` column separators and decimal commas, preceded
    by station metadata lines and the `N`/`R`/`I`/`@`/`V`/`P` quality-flag
    legend. Live checks on `2026-12-21` showed pre-validated (`P`) `idro_l`
    rows extending through `30/09/2026` (~2–3 months behind live date).
  - **Product legends, station archive descriptors, and reference pages:**
    `GET https://www.sir.toscana.it/archivio/stazione_full.php?IDS={station}`
    (station archive entry link),
    `GET https://www.sir.toscana.it/archivio/stazione.php?IDST={type}&IDS={station}`
    (read-only station product descriptor; for `IDST=idro_l_15` this renders
    the `archivio/actions.php?` email + CAPTCHA request form without submitting
    it),
    `GET https://www.sir.toscana.it/archivio/dati.php?LEGEND=1&IDST={type}&IDS={station}`
    (product title, related products, and legend),
    `https://www.sir.toscana.it/licenze`,
    `https://www.sir.toscana.it/competenze-attivita`,
    `https://www.sir.toscana.it/criteri-validazione`,
    `https://www.sir.toscana.it/strati-gis`, and
    `https://www.sir.toscana.it/consistenza-rete`.
  - **Empty-product vs. invalid-station behavior (probed `2026-12-21`):**
    - A valid station lacking a requested product (e.g., `TOS10004860` on
      `idro_h12`, or `CB-BIS` `TOS04000013` on `idro_l`) returned `HTTP 200`
      with a 21-line header-only CSV (blank station metadata, `Lat 0.000`,
      `Lon 0.000`, column header, `0` data rows).
    - An invalid station ID (`TOS99999999` on `idro_p`) returned `HTTP 500`
      with an empty body.

## Licence, terms, and attribution

- `https://www.sir.toscana.it/licenze` explicitly states that SIR data are
  distributed under **Creative Commons Attribution-ShareAlike 4.0 International
  (`CC BY-SA 4.0`)**, permitting sharing, adaptation, and commercial reuse
  subject to Attribution and ShareAlike conditions, and gives the publisher
  attribution example:
  *"Settore Idrologico e Geologico Regionale (SIR) - Regione Toscana. Dati
  distribuiti con licenza Creative Commons CC BY-SA 4.0."*
- Retain the raw `/licenze` recording so later catalogue and provider
  declarations satisfy `verified_public_recording` `exact_text` parity verbatim
  in Italian (never putting translations, paraphrases, or RivRetrieve-authored
  notes in `exact_text`).
- **No external agency correspondence is required or authorized** in Step 1.

## Settled v1 scope and exclusions

### In-scope v1 archive products
1. **`idro_p` — Daily mean discharge** (*Portate idrometriche medie giornaliere
   - Sez. C*, `Portata [mc/s]`): confirmed downloadable on both automatic
   (e.g., `TOS01004005` Carrara) and traditional stations (e.g., `TOS10004860`
   Burgianico, `7,691` validated rows `1940-01-01` to `1997-12-31`).
2. **`idro_l` — Daily mean stage** (*Livelli idrometrici medi giornalieri*,
   `Livello [m]`): confirmed downloadable on automatic (e.g., `TOS01004005`,
   `2004-01-02` to `2026-09-30`) and traditional stations (e.g., `TOS10004860`,
   `1999`).
3. **`idro_h12` — Historical daily stage observations** (*Osservazioni
   idrometriche giornaliere - Sez. B, Tab. 1*, `Livello [m]`): newly identified
   on `download.php` (confirmed live at `TOS02004011` Canevara: `11,339`
   validated rows `1951-01-01` to `1996-12-31`). Keep `idro_h12` as a
   **distinct `SourceSeries` variant** from `idro_l` so historical *Annali
   Idrologici Sez. B, Tab. 1* staff-gauge observations are never conflated with
   daily-mean `idro_l`; exact statistic and observation-time semantics are
   established in Step 3.

### In-scope v1 station universe
- **All SIR-managed (`REG-TOS` + `SIM-PI`) automatic and traditional river
  stations** from `ajax_stations.php` (`223` `Automatiche SIR` [`REG-TOS`] +
  `40` `Tradizionali` [`39 REG-TOS` + `1 SIM-PI`] = `263` stations before
  coastal filtering as of `2026-12-21`), enriched with WFS `geo:cf_idrometri`
  and `geo:cf_bacini_sottesi_2022`. This corrects legacy PR #102 and `#361`'s
  WFS-only focus (`204` active features: `193` `REG-TOS` automatic SIR
  stations, `7` partner-managed stations, and `4` Orbetello Lagoon stations),
  which omitted `30` non-WFS automatic SIR stations and all `40` traditional
  SIMN stations.

### Explicit v1 exclusions
- **15-minute stage (`idro_l_15`):** gated behind an email + CAPTCHA request
  form (`archivio/actions.php?action=sendRequest`). Never bypass or automate
  CAPTCHA/request forms.
- **River water temperature:** confirmed absent from SIR's public river archive.
  SIR's *Termometria* section (`termometria-pub`, `geo:cf_termometri`,
  `stazioni.php?type=termo`) measures meteorological air temperature (`Quota
  dal suolo [m]`), and live checks of stations listing `termometro acqua` in
  their description (`TOS02004011` Canevara, `TOS13000001` Sonda Rosano)
  confirmed no water-temperature archive product is exposed.
- **Partner-managed stations (`CB-BIS`, `CB-PF`, `REG-LIG`, `ATO`, `REG-EMR`,
  `REG-UMB` — `41` stations in `ajax_stations.php`):** excluded so `it_sir`
  stays scoped to SIR's own network and avoids duplicating `it_arpae` border
  gauges (`TOS30250000` Marradi, `TOS30150800` Pracchia) or empty consortium
  entries (`CB-BIS` `TOS04000013` returned a 21-line header-only CSV; SIR's own
  archive UI enables `Archivio storico` only for `REG-TOS`).
- **Marine, harbour, coastal tide (`mareografo`), and coastal-lagoon gauges:**
  excluded upfront as outside RivRetrieve's river scope (consistent with
  `it_arpae` and `se_smhi`), including the `4` Orbetello Lagoon gauges in WFS
  `cf_idrometri` (`TOS03003111` Fibia, `TOS03003116` Diga, `TOS03003117` Nassa,
  `TOS03003118` Ansedonia — `quota=0`, `zero_idrometrico=0`, tidal levels),
  `mareografo` stations (`TOS01005981` Livorno Mareografo, `TOS02004055` Forte
  dei Marmi), and `TOS03006000` Giglio Porto. Exact station-by-station auditing
  belongs to Step 2.
- **Non-river networks and non-series products:** precipitation, air
  temperature, wind, humidity, pressure, groundwater piezometers (`freati`),
  tide (`mareo`), snow (`nivo`), radiation (`radio`), rating curves and
  flow-duration tables (`idro_curve`, `idro_ec`), and single-snapshot live
  monitor readings (`monitoraggio/actions.php`).

## Material unknowns carried forward to later Efforts

- **Step 2 (#1515):** Complete station-by-station river vs. coastal/lagoon
  audit across the `REG-TOS`/`SIM-PI` universe; reconciliation across
  `ajax_stations.php`, WFS `geo:cf_idrometri`, `stazioni.php?type=idro`, and
  CSV headers; `EPSG:3003` (`PyprojCrsConversion`) vs. CSV/AJAX WGS84
  coordinate precision (including coarsely rounded traditional coordinates such
  as `TOS10005700` Casamallecchi at `43.0, 11.0`); `geo:cf_bacini_sottesi_2022`
  `sup_kmq` coverage; and verified per-station availability across `idro_p`,
  `idro_l`, and `idro_h12`.
- **Step 3 (#1516):** Exact daily-mean temporal support (`gg/mm/aaaa`) for
  `idro_l` and `idro_p`, exact historical statistic and observation-time
  semantics of `idro_h12` (*Sez. B, Tab. 1*), stage vertical datum
  (`zero_idrometrico`), `@` missing-value sentinel semantics, and declared
  `AnnotationSchema` mappings for `N`/`R`/`I`/`@`/`V`/`P` with official
  `reference_url` links (e.g., `/criteri-validazione`).
- **Step 4 (#1517):** Whole-record CSV acquisition and client-side clipping,
  distinguishing 21-line empty CSVs (`HTTP 200`) from invalid-station errors
  (`HTTP 500`) and transient failures, pre-validated (`P`) ~2–3 month lag and
  revisions, discontinuous multi-year discharge records, and any observed
  throttling under real acquisition load.

## Step 1 execution deliverables and acceptance

Execute the Step 1 evidence and documentation work in the private
[RivRetrieve/verification-evidence](https://github.com/RivRetrieve/verification-evidence)
repository, following its branch and archive-intake conventions:

1. **Mark Step 1 in progress on tracker `#870` when execution starts:** Fetch
   the latest body of [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
   immediately before editing and change only `it_sir`'s line from `- [ ]` to
   `- [ ] 🚧`, appending a short status note naming `port/it-sir` and `#1514`
   per [provider-ports.md](../../docs/maintenance/provider-ports.md#keep-the-provider-ports-tracker-current).
2. **Acquire, archive, and verify genuine Step 1 originals:** Capture politely
   (anonymous, `User-Agent: RivRetrieve`, serial, `>= 1.2 s` minimum interval),
   publish, and register manifest-bound originals with receipts in
   `RivRetrieve/verification-evidence`, validated per the
   `verification-evidence` README (e.g., `uv run --isolated --frozen python -B
   -m archive validate --catalogue inventory/collections.json` and an
   independent `uv run --isolated --frozen python -B -m archive fetch`
   byte-parity check to a fresh directory outside source checkouts), covering:
   - `robots.txt` probes (`www.sir.toscana.it/robots.txt` and
     `geo.sir.toscana.it/robots.txt`);
   - verbatim terms and reference pages: `/licenze`, `/competenze-attivita`,
     `/criteri-validazione`, `/strati-gis`, and `/consistenza-rete`;
   - station inventory and GIS originals: `ajax_stations.php` (`types=idro`
     full, plus `models=sir` and `models=trad`, retaining raw bytes faithfully
     including Latin-1 bytes), WFS `GetCapabilities`, `geo:cf_idrometri`,
     `geo:cf_bacini_sottesi_2022`, a `geo:cf_termometri` sample (witnessing
     air-temperature exclusion), and `monitoraggio/stazioni.php?type=idro`;
   - representative product legends (`archivio/dati.php?LEGEND=1&IDST=...&IDS=...`)
     and genuine archive CSVs across all three in-scope products and both
     automatic and traditional networks: `idro_l` and `idro_p` on an automatic
     station (e.g., `TOS01004005` Carrara), `idro_p` and `idro_l` on a
     traditional station (e.g., `TOS10004860` Burgianico), and `idro_h12` on a
     historical *Sez. B, Tab. 1* station (e.g., `TOS02004011` Canevara);
   - exclusion and boundary/error witnesses:
     - read-only `archivio/stazione.php?IDST=idro_l_15&IDS=TOS01004005`
       (substantiating the email + CAPTCHA request form for 15-minute stage;
       never submit or automate `archivio/actions.php`);
     - `archivio/stazione_full.php?IDS={station}` and
       `archivio/dati.php?LEGEND=1&IDST=idro_l&IDS={station}` on a station
       listing `termometro acqua` (e.g., `TOS02004011` or `TOS13000001`),
       substantiating the absence of river water-temperature archive products;
     - partner-managed station witnesses:
       `archivio/download.php?IDST=idro_l&IDS=TOS04000013` (`CB-BIS`, 21-line
       header-only empty CSV) and
       `archivio/download.php?IDST=idro_l&IDS=TOS30250000` (`REG-EMR` Marradi,
       substantiating cross-agency duplication with `it_arpae`), alongside
       `/consistenza-rete` showing the `REG-TOS` archive-link guard;
     - an empty-product 21-line CSV on an in-scope station
       (`archivio/download.php?IDST=idro_h12&IDS=TOS10004860`) and an
       invalid-station `HTTP 500` witness
       (`archivio/download.php?IDST=idro_p&IDS=TOS99999999`).
   - If live station counts drift slightly on capture day under the same open
     `CC BY-SA 4.0` terms, record the actual retained counts and note the delta
     against `2026-12-21`; pause and escalate to the maintainer only on a
     material contradiction (such as restrictive terms or blocked CSV access).
3. **Create the single continuing private research record:** Confirm no prior
   `it_sir` research record exists in `RivRetrieve/verification-evidence` (or
   extend it if one does), then author `research/it-sir-source-access.md`
   strictly scoped to Step 1 (verified publisher/access facts, `robots.txt`,
   settled v1 scope and exclusions, verbatim Italian licence/attribution
   excerpts verified byte-exact against retained `.body` files, dated live
   checks, confirmations/corrections against `#361` and legacy PR #102, and
   material unknowns carried forward). Later Efforts extend this same file
   rather than creating parallel records.
4. **Public handoff:** Once the retained Step 1 originals and
   `research/it-sir-source-access.md` are published and merged in
   `RivRetrieve/verification-evidence` and substantiate every claim above:
   - append a concise Program-level note on
     [#361](https://github.com/RivRetrieve/RivRetrieve/issues/361) recording the
     settled v1 scope (`idro_p`, `idro_l`, `idro_h12`; `REG-TOS` + `SIM-PI`
     automatic and traditional river stations via `ajax_stations.php` enriched
     with WFS `cf_idrometri` and `cf_bacini_sottesi_2022`), water-temperature
     absence, and the coastal/partner exclusions;
   - post a concise, safe public handoff summary on
     [#1514](https://github.com/RivRetrieve/RivRetrieve/issues/1514) (keeping
     private originals out of public issues and this repository), close `#1514`,
     and confirm `#870` stays `- [ ] 🚧` (not ticked until Step 8 merges into
     `main`).

Step 1 is complete when the manifest-bound Step 1 originals and continuing
private research record in `RivRetrieve/verification-evidence` substantiate
every source, access, terms, and scope claim above, `#870` is current, `#361`
carries the Program-level scope update, and the safe public handoff summary is
posted and `#1514` is closed. Stop at the Step 1 handoff; do not begin
Steps 2–7.
