# Spain (Catalonia): ACA Internal River Basins (`es_aca`) — source, scope and access

Establish Step 1 of the `es_aca` provider port: who measures and publishes the
*Agència Catalana de l'Aigua* (ACA) river hydrometric datasets for Catalonia's
internal river basins (*Conques Internes de Catalunya*), which official open-data
views and station subsets RivRetrieve will cover in v1, which programmatic routes
and boundary behaviors are reachable, and under what licence, attribution, and
request-policy terms. Later Efforts build the station catalogue, series
semantics, retrieval behavior, provider integration, verification, and user
documentation on this boundary.

Verified completion of the Step 1 work below completes
[#1551](https://github.com/RivRetrieve/RivRetrieve/issues/1551), Step 1 of
[Program #542](https://github.com/RivRetrieve/RivRetrieve/issues/542) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access)
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/es-aca` as the base branch for all
PRs in Steps 1–7 (**never `main`**). `port/es-aca` already exists on GitHub
(branched from `main` at `454148cd`); reuse it. Step 1 itself makes **no
provider code, packaged catalogue, or user documentation changes in
`RivRetrieve/RivRetrieve`**; its deliverables are the verified manifest-bound
Step 1 originals and initial continuing private research record in
`RivRetrieve/verification-evidence`, keeping tracker `#870` current (marked
`- [ ] 🚧` when Step 1 execution starts), recording the Program-level scope
update on `#542`, and posting the safe public handoff summary on `#1551`.
Exploratory leads in `#542` (and third-party `pySDIM`) are leads to re-verify
against retained genuine responses, not adopted authority.

## Source and access

- **Publisher and network:** **Agència Catalana de l'Aigua (ACA)**,
  *Departament de Territori, Habitatge i Transició Ecològica*, **Generalitat de
  Catalunya**. ACA operates the river gauging network (*estacions d'aforament*)
  across Catalonia's internal river basins (*Conques Internes de Catalunya*) and
  publishes its open river-flow datasets on the Generalitat's official Socrata
  Open Data Portal (`https://analisi.transparenciacatalunya.cat`) as EU
  High-Value Datasets (*Dades d'Alt Valor: Observació de la Terra i medi
  ambient*).
- **Provider identity and working access kind:** `provider_id` is `es_aca`.
  Adopt an anonymous `ProviderDeclaration` with `LiveStages`
  (`required_credentials=()`, `optional_credentials=()`) over HTTPS `GET`
  against the official Socrata SODA / SoQL JSON API on
  `analisi.transparenciacatalunya.cat`. Do not declare an optional Socrata
  `X-App-Token` credential upfront; revisit that only if Step 4 observes
  anonymous throttling. Confirm access behavior against retained genuine
  originals.
- **Request pacing and `robots.txt` (probed `2026-12-22`; retain and verify in
  Step 1):**
  - `https://analisi.transparenciacatalunya.cat/robots.txt` explicitly allows
    `/resource/` and `/api/views/` and declares `Crawl-delay: 1`.
  - Use polite serial pacing (`>= 1.0 s`, e.g., `1.0–1.2 s` minimum interval,
    `User-Agent: RivRetrieve`) for Step 1 archive captures, and use
    `PublisherServicePolicy` (`>= 1.0 s` minimum interval, serial
    `max_in_flight=1`) as the working baseline unless Step 4 observes
    throttling or stricter published guidance.
- **Reachable routes, formats, and boundary behaviors (probed `2026-12-22`;
  retain and verify in Step 1):**
  - **Socrata dataset view metadata (JSON):**
    `GET https://analisi.transparenciacatalunya.cat/api/views/{view_id}.json`
    for admitted views (`hprm-xuw7`, `mmzz-keb8`, `9evs-b5nk`) and excluded
    views (`3yr3-vq6y`, `2bwe-vgpr`), providing dataset titles, descriptions,
    column definitions (including `nivell_qualitat` code definitions),
    attribution, licence identifier (`SEE_TERMS_OF_USE`), and update timestamps.
  - **Socrata SoQL observation API (JSON):**
    `GET https://analisi.transparenciacatalunya.cat/resource/{view_id}.json?...`
    supporting `$select`, `$where`, `$group`, `$order`, `$limit`, and `$offset`.
    - Shared columns across `hprm-xuw7`, `mmzz-keb8`, and `9evs-b5nk`: `dia`,
      `codi_estacio`, `estacio`, `conca`, `subconca`, `utm_x`, `utm_y`,
      `tipus_variable` (`Cabal riu`, `Nivell riu`), `codi_variable`,
      `descripcio_variable`, `nivell_qualitat`, `valor`, `unitat_mesura`
      (`m³/s`, `m`), plus `hora` on the 5-minute views (`mmzz-keb8`,
      `9evs-b5nk`).
    - Unindexed full-table `GROUP BY` queries across large 5-minute views can
      time out (`socket.timeout` observed on `3yr3-vq6y`); filter probes by
      `codi_estacio` and/or `dia`.
  - **Empty-response vs. invalid-station behavior (probed `2026-12-22`):**
    - Querying a non-existent station code
      (`codi_estacio='NONEXISTENT999'`) on `hprm-xuw7` returned `HTTP 200` with
      an empty JSON array `[]` — indistinguishable from a valid station with no
      rows in a requested date window without checking the station catalogue.

## Licence, terms, and attribution

- Socrata view metadata for all three admitted datasets lists
  `attribution: "Agència Catalana de l'Aigua (ACA)"` (or typographic apostrophe
  `l’Aigua`) and `licenseId: "SEE_TERMS_OF_USE"` (no SPDX identifier in view
  metadata).
- Both `https://aca.gencat.cat/ca/inici` and the Generalitat's Open Data portal
  link to `https://web.gencat.cat/ca/avis-legal` (*Condicions generals de
  reutilització*) and
  `https://web.gencat.cat/ca/generalitat/dades-indicadors/dades-obertes/llicencies`.
  Those official pages authorize free commercial and non-commercial reuse
  (reproduction, distribution, public communication, transformation) under
  **Ley 37/2007** and **Llicència oberta d'ús d'informació – Catalunya** (or
  **Creative Commons CC0**), subject to citing the source, indicating the date
  of last update, and not altering or distorting the meaning of the
  information.
- Retain raw recordings of `https://web.gencat.cat/ca/avis-legal`,
  `https://web.gencat.cat/ca/generalitat/dades-indicadors/dades-obertes/llicencies`,
  `https://aca.gencat.cat/ca/inici` (documenting the footer link to
  `web.gencat.cat/ca/avis-legal`), and the Socrata view metadata JSONs so later
  catalogue and provider declarations (`license=None` unless the publisher
  later assigns a short licence identifier on the dataset view, with verbatim Catalan
  `terms` and `citation` statements) satisfy `verified_public_recording`
  `exact_text` parity verbatim in Catalan. Never put translations, paraphrases,
  or RivRetrieve-authored notes in `exact_text`.
- **No external agency correspondence is required or authorized** in Step 1.

## Settled v1 scope and exclusions

Live catalog discovery on `2026-12-22` revealed three clean official ACA
Socrata datasets not mentioned in `#542` (`hprm-xuw7`, `mmzz-keb8`,
`9evs-b5nk`), allowing v1 to deliver clean daily and historical 5-minute river
discharge and stage purely through the official stateless Socrata Open Data API.

### In-scope v1 datasets
1. **`hprm-xuw7` — Daily river discharge and stage (`2000-01-01` → present):**
   *Cabals dels rius a les conques internes de Catalunya* (updated daily;
   probed through `2026-12-20`), covering `99` distinct stations total (`91`
   `EA*` river gauges + `8` `E<digits>` reservoirs; `96` stations with
   `Cabal riu` [`m³/s`, `575,520` rows] and `89` stations with `Nivell riu`
   [`m`, `559,424` rows]), with `nivell_qualitat` (`NQ_REV1`, `NQ_REV0`,
   `NQ_MAN`, `NQ_CEDEX`, and `724` nulls). Live probes across `2010`, `2020`,
   `2024`, May–June `2026`, and Dec `2026` confirmed clean `m³/s` and `m`
   units with no systemic 1000× unit bug (an exploratory `2026-12-22` check
   against SDIM daily `Mitjana` at `EA012` also agreed to 3 decimals; exact
   daily-mean semantics are formally verified in Step 3).
2. **`mmzz-keb8` — Historical 5-minute river discharge and stage (`1996-01-01` →
   `2009-12-31`):** *Cabals dels rius a les conques internes de Catalunya
   1996-2009 (dades en temps de registre)*. Probed clean in `m³/s` and `m`
   (`81` `EA*` station-variables on `2008-05-15`, max `25.7 m³/s` and
   `1.56 m`).
3. **`9evs-b5nk` — Historical 5-minute river discharge and stage (`2010-01-01` →
   `2019-12-31`):** *Cabals dels rius a les conques internes de Catalunya
   2010-2019 (dades en temps de registre)*. Probed clean in `m³/s` and `m`
   (`89` `EA*` station-variables on `2018-05-15`, max `121.1 m³/s` and
   `1.99 m`).

### In-scope v1 station and variable universe
- **River discharge (`Cabal riu`) and stage (`Nivell riu`) only** across all
  `EA*` ACA river gauging stations in `hprm-xuw7`, `mmzz-keb8`, and `9evs-b5nk`
  (`91` `EA*` stations in `hprm-xuw7` as of `2026-12-22`; composite `EA*_*`
  codes observed in the 5-minute archives such as `EA066_C4066`, `EA078_C4078`,
  and `EA121_C4121_E09` are subject to Step 2/3 classification).
- **Include the 3 ACA-operated Riu de Siurana river gauges** tagged
  `conca = "L'ebre"` (`EA041`, `EA111`, `EA112`): cross-checking against
  `origin/port/es-cedex` confirmed `es_cedex` (`#341`) has **0 gauges** in
  Catalonia's internal basins and **0 gauges** in the Siurana sub-basin.

### Explicit v1 exclusions
- **`3yr3-vq6y` (2020–present 5-minute Socrata dataset):** excluded in v1 due
  to a live-verified upstream 1000× ingestion corruption affecting **both**
  `Cabal riu` (`m³/s` × 1000) and `Nivell riu` (`m` × 1000) that varies by
  **both station and date** under identical `"m³/s"` and `"m"` unit strings:
  - On `2024-05-15`, `EA004` is published in true `m³/s` (`0.916`, `0.908`),
    whereas `EA110` is 1000× inflated (`139`, `148` vs. `0.246 m³/s` in
    `hprm-xuw7`) and `EA110` stage is 1000× inflated (`157.38` vs. `0.157 m`);
    similarly `EA080` on `2020-01-22` is `344800` vs. `519.571 m³/s`.
  - Affected stations flipped `×1000` → `×1` on `2026-05-13`, reverted to
    `×1000` on `2026-05-28..2026-06-15`, had a 4-day gap (`2026-06-16..19`),
    and resumed `×1` on `2026-06-20`.
  - Because clean and corrupted rows coexist on the same date with no flag,
    silently dividing by 1000 would corrupt valid stations. Retain corruption
    witnesses and document the exclusion; do not contact ACA in Step 1.
- **`2bwe-vgpr` (*Nivell d'aforament de rius de les conques internes de
  Catalunya*):** officially deprecated in its dataset description and replaced
  by `hprm-xuw7`.
- **ACA SDIM (`https://aplicacions.aca.gencat.cat/sdim21/`):** deferred to a
  future follow-up. Exploratory leads from `#542` and `pySDIM` (not Step 1
  retention targets) indicate SDIM exposes pre-2000 daily history back toward
  ~1950 and ~7 additional historical station codes via a stateful 5-step
  `JSESSIONID` `.xlsx` flow with HTTP `202` truncation splits and no
  `nivell_qualitat` column, while the landing page carries a footer copyright
  notice (`© Agència Catalana de l'Aigua - Tots els drets reservats`).
  Deferring SDIM keeps v1 cleanly on the official stateless Open Data API.
- **Reservoir stations (`E<digits>`, distinct from `EA*`; `8` stations in
  `hprm-xuw7`:** `E01`, `E06`, `E07`, `E12`, `E13`, `E14`, `E16`, `E18`,
  *Embassament de ...*): excluded as non-river stations (along with any
  non-river reservoir, canal, or groundwater datasets such as `gn9e-3qhr`,
  `vjx7-6kcp`, `6899-hrme`).
- **River water temperature:** confirmed absent from the Catalan Open Data
  Portal (`4baz-cjv2` is coastal beach bathing safety). The SDIM landing page
  separates its WFD analytical water-quality monitoring (*Resultats analítics*)
  from river quantity controls, and exploratory `pySDIM` leads place
  `Temperatura de l'aigua` (`0001:0022`) in that separate analytical quality
  network, which is excluded from v1 (no SDIM quality-endpoint capture is
  required in Step 1).

## Material unknowns carried forward to later Efforts

- **Step 2 ([#1552](https://github.com/RivRetrieve/RivRetrieve/issues/1552)):**
  Full station census and reconciliation across `hprm-xuw7`, `mmzz-keb8`, and
  `9evs-b5nk` (including composite station codes observed in the 5-minute
  archives such as `EA066_C4066`, `EA078_C4078`, and `EA121_C4121_E09`, and
  confirming whether any non-`EA*` codes appear anywhere in `mmzz-keb8` or
  `9evs-b5nk`), verifying UTM coordinate CRS (`EPSG:25831` lead) via
  `PyprojCrsConversion`, empirical station-product coverage, curated Format v4
  station metadata fields, and `declarations/es_aca/station_metadata.json`.
- **Step 3 ([#1553](https://github.com/RivRetrieve/RivRetrieve/issues/1553)):**
  Full-span unit sanity checks across `hprm-xuw7`, `mmzz-keb8`, and `9evs-b5nk`
  (including investigating isolated raw `NQ_REV0`/`NQ_MAN` outlier records
  observed in `hprm-xuw7` such as `EA098` `3369195` and `EA096` `3040445`),
  verifying daily-mean vs. 5-minute instantaneous semantics, multi-station
  `dia`/`hora` timezone and DST behavior, stage vertical datum, composite
  river+canal series handling (`EA121_C4121_E09`), and declared
  `AnnotationSchema` mappings for `nivell_qualitat` (`NQ_REV1`, `NQ_CEDEX`,
  `NQ_MAN`, `NQ_REV0`, and nulls).
- **Step 4 ([#1554](https://github.com/RivRetrieve/RivRetrieve/issues/1554)):**
  `SourceRequestPlanner` SoQL paging and windowing (`$limit`/`$offset` with
  deterministic `$order`) across `hprm-xuw7`, `mmzz-keb8`, and `9evs-b5nk`,
  indexed query predicates (`codi_estacio`/`dia`) preventing timeouts, empty
  `HTTP 200 []` vs. error handling, and verifying whether anonymous Socrata
  throttling ever requires adding an optional `X-App-Token`.

## Step 1 deliverables and evidence of completion

An implementing agent completes `#1551` by delivering the following in order,
without touching provider code, packaged catalogues, or user docs in
`RivRetrieve/RivRetrieve`:

1. **Keep `#870` current:** Fetch the latest body of
   [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) immediately
   before editing and update only the `es_aca` line from `- [ ]` to `- [ ] 🚧`,
   noting `*(in progress on port/es-aca, #542)*`.
2. **Capture and archive verified Step 1 originals:** Acquire, manifest, and
   publish genuine Step 1 source bodies with receipts in
   `RivRetrieve/verification-evidence`, validated per the
   `verification-evidence` README (e.g.,
   `uv run --isolated --frozen python -B -m archive validate --catalogue inventory/collections.json`
   and an independent `uv run --isolated --frozen python -B -m archive fetch`
   byte-parity check to a fresh directory outside source checkouts), covering:
   - `robots.txt` (`https://analisi.transparenciacatalunya.cat/robots.txt`);
   - verbatim Catalan terms, licence, and publisher pages:
     `https://web.gencat.cat/ca/avis-legal`,
     `https://web.gencat.cat/ca/generalitat/dades-indicadors/dades-obertes/llicencies`,
     and `https://aca.gencat.cat/ca/inici`;
   - Socrata view metadata JSONs (`/api/views/{id}.json`) for all three
     admitted views (`hprm-xuw7`, `mmzz-keb8`, `9evs-b5nk`) and excluded views
     (`3yr3-vq6y`, `2bwe-vgpr`), plus a Socrata catalog search witness showing
     no river water-temperature dataset;
   - lightweight `hprm-xuw7` SoQL summary-count witnesses (grouped counts and
     date spans by `tipus_variable`/`unitat_mesura`, `nivell_qualitat`, and
     distinct `codi_estacio`/`estacio` confirming the `EA*` vs. `E<digits>`
     reservoir prefix separation);
   - small genuine observation samples across all three admitted views covering
     both `Cabal riu` (`m³/s`) and `Nivell riu` (`m`), including a Siurana
     `conca = "L'ebre"` gauge (e.g., `EA111`);
   - empty-response boundary witness on `hprm-xuw7`
     (`codi_estacio='NONEXISTENT999'` → `HTTP 200 []`);
   - `3yr3-vq6y` exclusion witnesses demonstrating the per-station and per-date
     1000× corruption on both discharge and stage (`EA004` clean vs. `EA110`
     corrupted on `2024-05-15`, plus `EA110` flipping across `2026-05-12`,
     `2026-05-13`, `2026-05-29`, `2026-06-14`, and `2026-06-20`, paired with
     clean `hprm-xuw7` daily values on the same dates);
   - lightweight SDIM deferral witness (`aplicacions.aca.gencat.cat/robots.txt`
     `404` and `/sdim21/` landing page HTML showing the footer copyright line
     and dual-network description separating analytical water-quality monitoring
     from river quantity series; do not scrape SDIM `.xlsx` or WFD quality
     endpoints in Step 1).
   - If live station or row counts drift slightly on capture day under the same
     open terms, record the actual retained counts and note the delta against
     `2026-12-22`; pause and escalate to the maintainer only on a material
     contradiction (such as restrictive licence changes, blocked SoQL access,
     or systemic unit corruption discovered inside `hprm-xuw7`, `mmzz-keb8`, or
     `9evs-b5nk`).
3. **Create the single continuing private research record:** Confirm no prior
   `es_aca` research record exists in `RivRetrieve/verification-evidence` (or
   extend it if one does), then author `research/es-aca-source-access.md`
   strictly scoped to Step 1 (verified publisher/access facts, `robots.txt`,
   settled v1 scope and exclusions, verbatim Catalan licence/attribution
   excerpts verified byte-exact against retained `.body` files, dated live
   checks, reconciliation against `#542` and `es_cedex` `#341`, and material
   unknowns carried forward, explaining which implementation or user claim each
   material unknown affects). Later Efforts extend this same file rather than
   creating parallel records.
4. **Public handoff:** Once the retained Step 1 originals (Deliverable 2) and
   `research/es-aca-source-access.md` are published and merged in
   `RivRetrieve/verification-evidence` and substantiate every adopted Step 1
   source, access, terms, and scope claim:
   - append a concise Program-level comment on
     [#542](https://github.com/RivRetrieve/RivRetrieve/issues/542) recording the
     settled v1 scope (`hprm-xuw7` daily 2000–present + `mmzz-keb8` 1996–2009
     and `9evs-b5nk` 2010–2019 5-min; all `EA*` river gauges including the 3
     non-overlapping Siurana gauges; excluding corrupted `3yr3-vq6y`, deprecated
     `2bwe-vgpr`, `E<digits>` reservoirs, water temperature, and deferring SDIM);
   - post a concise, safe public handoff summary on
     [#1551](https://github.com/RivRetrieve/RivRetrieve/issues/1551) (keeping
     private originals out of public issues and this repository), close `#1551`,
     and confirm `#870` stays `- [ ] 🚧` (not ticked until Step 8 merges into
     `main`).

Step 1 is complete when the manifest-bound Step 1 originals (Deliverable 2) and
continuing private research record in `RivRetrieve/verification-evidence`
substantiate every adopted Step 1 source, access, terms, and scope claim,
`#870` is current, `#542` carries the Program-level scope update, and the safe
public handoff summary is posted and `#1551` is closed. Stop at the Step 1
handoff; do not begin Steps 2–7.
