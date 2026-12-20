# Germany (Nationwide): BfG/LAWA NIWIS (`de_niwis`) — source, scope and access

Establish Step 1 of the `de_niwis` provider port: who measures and publishes
Germany's nationwide BfG/LAWA Niedrigwasser-Informationssystem (NIWIS) river
hydrometric data, which stations and observation products RivRetrieve will cover
in v1, which programmatic routes are permitted and reachable, and under what
multi-licence and attribution terms. Later Efforts build the station catalogue,
series semantics, retrieval behavior, provider integration, verification, and
user documentation on this boundary.

Verified completion of the Step 1 work below completes
[#1437](https://github.com/RivRetrieve/RivRetrieve/issues/1437), Step 1 of
[Program #1375](https://github.com/RivRetrieve/RivRetrieve/issues/1375)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access)
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/de-niwis` as the base branch for all
PRs in Steps 1–7 (**never `main`**). `port/de-niwis` already exists on GitHub
(branched from `main`); reuse it. Step 1 itself makes **no provider code or
catalogue changes in `RivRetrieve/RivRetrieve`**; its deliverables are the
verified Step 1 originals and initial continuing private research record in
`RivRetrieve/verification-evidence`, keeping tracker `#870` current (marked
`- [ ] 🚧` when Step 1 execution starts), and the safe public handoff summary
on `#1437`. Exploratory notes in `#1375` (2026-12-18) are leads to re-verify
against retained genuine responses, not adopted authority.

## Source and access

- **Publisher and network:** Bundesanstalt für Gewässerkunde (BfG), Referat M1
  (*Hydrologische Grundsatzangelegenheiten, Hydrometrie und Gewässerphysik*,
  Am Mainzer Tor 1, 56068 Koblenz), operating NIWIS
  (`https://niwis-online.de`) on behalf of the Bund/Länder-Arbeitsgemeinschaft
  Wasser (LAWA) and participating federal and state authorities (WSV plus 14
  German *Länder* for surface water).
- **Provider identity and working access kind:** `provider_id` is `de_niwis`.
  Adopt anonymous `LiveStages` (`required_credentials=()`,
  `optional_credentials=()`) over HTTPS `GET` against
  `https://niwis-online.de/api/daten` (UTF-8 JSON default), confirming access
  behavior against retained genuine originals.
- **Request pacing and published limits:** Neither the API documentation
  (`/api/redaktion/215`) nor the terms of use
  (`/api/redaktion/seitenlink/NUTZUNGSBEDINGUNGEN`) publishes a numeric request
  rate limit — only general lawful/non-abusive use wording (§2.1) and a
  per-request observation cap of **15,000 rows** (sorted descending by date).
  Use RivRetrieve's conservative shared default (`DEFAULT_SERVICE_POLICY`:
  `1.0 s` minimum interval, serial `max_in_flight=1`) for Step 1 probes and as
  the working baseline for `service_policies` in Step 5 unless Step 4 observes
  throttling or a stricter published limit.
- **Route access, SPA documentation endpoints, and `robots.txt` (probed
  2026-12-20; retain and verify in Step 1):**
  - `https://niwis-online.de/robots.txt` returned `HTTP 404` (no crawler
    restrictions).
  - Public portal pages under `https://niwis-online.de/redaktion/...` are an
    Angular SPA whose raw HTML returns only a 932-byte shell, but the
    underlying CMS JSON endpoints (configured via `/env-config.js`) return
    `HTTP 200` verbatim German HTML inside JSON directly over HTTPS:
    - `https://niwis-online.de/api/redaktion/215` (*NIWIS – API-Dokumentation*),
    - `https://niwis-online.de/api/redaktion/227` (*FAQ – Daten und Darstellung*),
    - `https://niwis-online.de/api/redaktion/seitenlink/NUTZUNGSBEDINGUNGEN`
      (*Nutzungsbedingungen/Haftungsausschluss*, id `212`),
    - `https://niwis-online.de/api/redaktion/seitenlink/DATENQUELLEN_UND_LIZENZEN`
      (*Datenquellen und Lizenzen*, id `210`).
  - Data endpoints under `https://niwis-online.de/api/daten`:
    - `GET /messstelle` — station list (`700` entries probed 2026-12-20; fields
      `messstelleNr`, `name`, `landcode`, `lizenz`, `messgroesse`).
    - `GET /stammdaten?messstelleNr=<id>` — per-station descriptive metadata
      (coordinates `breite`/`laenge`, `gewaesser`, `ezgGroesse`, `hoehePnp`,
      `hoehensystem`, `institution`, `betreiber`, `lizenz`, `messgroesse`,
      etc.). Invalid `messstelleNr` returned `HTTP 404` (`EntityNotFound`).
    - `GET /abfluss?messstelleNr=<id>&von=YYYY-MM-DD&bis=YYYY-MM-DD` and
      `GET /wasserstand?messstelleNr=<id>&von=YYYY-MM-DD&bis=YYYY-MM-DD` —
      daily surface-water observation arrays (`messstelleNr`, `datum`,
      `messwert`, `einheit`, `flag`). Omitting `von` returned `HTTP 400`
      (`MissingServletRequestParameterException`).
    - Both an invalid station (`INVALID_STATION_000`) and a valid station
      queried before 1991 (`1985-01-01`–`1985-01-31`) returned `HTTP 200 []` on
      `/abfluss`; full empty-response vs invalid-station semantics are
      established in Step 4.
    - `GET /wassertemperatur` returned `HTTP 404` (`NoResourceFoundException`);
      no sub-daily observation routes exist on the API.

## Settled product and station scope

### In-scope observation products (v1)

Scope v1 strictly to the two primary daily surface-water observation routes on
`https://niwis-online.de/api/daten`. Descriptions below ("daily mean") are
working scope descriptions from NIWIS documentation and live probes; formal
physical meaning, units, time-zone semantics, `-777.0` sentinel masking, and
`flag` annotations are established independently in Step 3
([#1439](https://github.com/RivRetrieve/RivRetrieve/issues/1439)).

1. **`GET /api/daten/abfluss`** — daily surface-water discharge (`Abfluss`,
   `m³/s` observed on probes).
2. **`GET /api/daten/wasserstand`** — daily surface-water stage (`Wasserstand`,
   `cm` observed on probes).

NIWIS FAQ (`/api/redaktion/227`) notes that values mix validated historical and
recent provisional daily means (*teilweise Rohdaten*) without a per-row
validation flag; carry that forward to Step 3 and Step 7 rather than inventing
a validation status.

### In-scope stations and jurisdictions (v1)

- **All `395` surface-water gauges across all 15 German jurisdictions** listed
  in `/api/daten/messstelle` (probed 2026-12-20: `314` listing both `Abfluss`
  and `Wasserstand`, `49` `Abfluss`-only, `32` `Wasserstand`-only; `0` missing
  `lizenz`; `0` stations mixing surface-water and groundwater/spring
  parameters).
- **Retain all 15 jurisdictions including overlapping federal/state networks:**
  - Adds **7 German states not yet covered in RivRetrieve** (`159` gauges):
    Thuringia (`DETH`: 61), Saxony (`DESN`: 34), Saxony-Anhalt (`DEST`: 21),
    Brandenburg (`DEBB`: 15), Hesse (`DEHE`: 13), Mecklenburg-Vorpommern
    (`DEMV`: 9), Saarland (`DESL`: 6).
  - Keeps **8 overlapping jurisdictions** (`236` gauges: `DEXX` WSV Federal 71,
    `DEBY` Bavaria 53, `DENW` NRW 46, `DEBW` Baden-Württemberg 26, `DERP`
    Rhineland-Palatinate 22, `DENI` Lower Saxony 10, `DESH` Schleswig-Holstein
    7, `DEBE` Berlin 1) so `de_niwis` is a complete nationwide subset and
    delivers multi-decade (`1991–present`) daily history where rolling
    providers (`de_pegelonline` 30-day, `de_rlp` 2-year) do not. Cross-checks
    on 2026-12-20 confirmed exact ID-suffix overlap on `53/53` `DEBY` gauges
    with `de_bayern` (`port/de-bayern`) and `21/22` `DERP` gauges with `de_rlp`
    (`port/de-rlp`); these cross-branch checks are background scope rationale
    only (Step 1 need not check out other port branches). Document overlap
    positioning clearly for users in Step 7.
- **Keep all `10` `cc by-sa 3.0` surface-water stations:** Retain all `9`
  `DEMV` gauges plus `DESM_DEXX581000` (*Mirow OP*, `landcode="DEXX"`,
  `institution="WSA Elbe"`, `betreiber="WSV und StALU Seenplatte"`) so
  Mecklenburg-Vorpommern remains covered.
- **Known catalogue-vs-observation mismatch (carry forward to Step 2):** Live
  probing confirmed `#1375`'s lead immediately — `DESM_DETH252401` lists only
  `["Abfluss"]` in both `/messstelle` and `/stammdaten`, yet
  `/api/daten/wasserstand` returned 19 daily rows (`2026-12-01`–`2026-12-19`,
  `cm`). Step 2 ([#1438](https://github.com/RivRetrieve/RivRetrieve/issues/1438))
  must resolve authoritative station-product membership empirically rather than
  trusting `/messstelle.messgroesse` blindly.

### Explicit exclusions (out of v1 scope)

- **Groundwater and spring stations (`305` stations):** Excluded upfront at the
  Program level as outside RivRetrieve's river scope (`291`
  `Grundwasserstand` via `/api/daten/grundwasserstand`, `14` `Quellschüttung`
  via `/api/daten/quellschuettung`; zero station overlap with the `395`
  surface-water gauges).
- **Derived drought / low-water indicators:** Exclude
  `/api/daten/abgeleiteteGroesse` and all `/berechne*` endpoints (daily
  deciles, NM7Q, LFI, MNQ, MQ, static/dynamic low-water classifications,
  *Klimaindikator Niedrigwassertage*) because they are derived climatology and
  drought indices rather than primary hydrometric observations. Retain a
  witness of `GET /api/daten/abgeleiteteGroesse` (no query parameters) in Step 1.
- **Water temperature and sub-daily observations:** Not published by NIWIS
  (`/api/daten/wassertemperatur` returned `HTTP 404`). Retain the `404`
  witness in Step 1.

## Terms, licence, and attribution

Live inspection on 2026-12-20 verified open reuse and redistribution across all
395 surface-water gauges while confirming an upstream discrepancy between
per-station metadata and the portal's prose licence cards:

- **Adopted v1 multi-licence and attribution terms:**
  - `NUTZUNGSBEDINGUNGEN` (§3.2) explicitly permits private, scientific, and
    commercial reuse, processing, and publication subject to citing the
    originating agency (`„[Name der Behörde]“`) and observing the applicable
    licence.
  - `DATENQUELLEN_UND_LIZENZEN` states the website defaults to `CC BY 4.0`,
    while raw gauge data are governed exclusively by each originating data
    provider's licence (*"Für die Nutzung solcher fremden Inhalte gelten
    ausschließlich die jeweiligen Lizenz- und Nutzungsbedingungen der
    ursprünglichen Datenanbieter"* — verify verbatim against the retained
    recording).
  - Record exact verbatim German substrings from the retained CMS JSON
    recordings (`NUTZUNGSBEDINGUNGEN` and `DATENQUELLEN_UND_LIZENZEN`) in the
    private research record, checking them against the **raw retained response
    bytes** (accounting for HTML entities such as `&auml;`/`&uuml;` or JSON
    escaping inside the CMS JSON payload rather than rendered text) so Step 2
    `SourceStatement.exact_text` `verified_public_recording` parity checks pass
    cleanly with no paraphrase or translation inside `exact_text`.
- **Per-station licence distribution in `/api/daten/messstelle` (395
  surface-water gauges, 0 null):**
  - `dl-zero-de/2.0`: `150` (`DEXX` 70, `DENW` 46, `DEBB` 15, `DEHE` 13, `DESL` 6)
  - `dl-by-de/2.0` (`117`: `DETH` 61, `DESN` 34, `DEST` 21, `DEBE` 1) and
    `dl-de/by-2-0` (`17`: `DENI` 10, `DESH` 7): `134` total
  - `cc-by/4.0`: `101` (`DEBY` 53, `DEBW` 26, `DERP` 22)
  - `cc by-sa 3.0`: `10` (`DEMV` 9 + `DESM_DEXX581000`)
- **Upstream discrepancy to retain and document transparently:** On
  `DATENQUELLEN_UND_LIZENZEN`, the per-state prose cards print `CC BY 2.0`
  (linking `creativecommons.org/licenses/by/2.0/`) for 10 states where
  `/api/daten/messstelle.lizenz` states `dl-zero-de/2.0` (`DEBB`, `DEHE`,
  `DENW`, `DESL`) or `dl-by-de/2.0` / `dl-de/by-2-0` (`DEBE`, `DESN`, `DEST`,
  `DETH`, `DENI`, `DESH`), and the *Bund* card prints `dl-de/zero-2-0` while
  jointly operated `DESM_DEXX581000` carries `cc by-sa 3.0`. Because every
  licence listed on either surface is an open licence permitting scientific and
  commercial reuse and redistribution, this does not block the port. Preserve
  per-station `lizenz` and `institution` in Step 2's retained native table, and
  document the per-state breakdown, the `cc by-sa 3.0` ShareAlike condition on
  those 10 gauges (including in the station-metadata publication notice), and
  the prose-card discrepancy clearly in the private research record and Step 7
  user documentation.
- **Agency correspondence policy:** No external inquiry to BfG (`niwis@bafg.de`)
  is required for Step 1 under the settled maintainer decision above. Do not
  send external correspondence without explicit maintainer authorization.

## Carry-forward boundaries for downstream Efforts

Do not settle or implement Steps 2–7 inside Step 1; record concrete Step 1
observations and pass open questions cleanly forward:

- **Step 2 ([#1438](https://github.com/RivRetrieve/RivRetrieve/issues/1438)):**
  Reconcile `/messstelle.messgroesse`, `/stammdaten.messgroesse`, and actual
  observation availability across all 395 surface-water gauges; verify native
  coordinate CRS/bounds (`breite`, `laenge`), descriptive metadata mappings
  (`gewaesser`, `ezgGroesse`, `hoehePnp`/`hoehensystem`, `institution`,
  `lizenz`), exact `de_pegelonline` overlap if useful, and approved packaged
  catalogue artifacts under the current station-metadata publication contract.
- **Step 3 ([#1439](https://github.com/RivRetrieve/RivRetrieve/issues/1439)):**
  Formal `SourceIdentity`, `PhysicalFacts`, units (`m³/s`, `cm`), daily mean
  (`Tagesmittelwerte`) temporal/time-zone semantics, vertical datums, `-777.0`
  sentinel masking, `AnnotationSchema` mappings for `flag` (`Fehlwert`,
  `BfGAdded`, `BfGUnplausibel`, `null`), and mixed validated/provisional status
  representation.
- **Step 4 ([#1440](https://github.com/RivRetrieve/RivRetrieve/issues/1440)):**
  `von`/`bis` inclusivity and date boundaries (`1991-01-01` through `T-1`),
  15,000-row cap and window chunking for >15,000-day spans, descending ordering,
  disambiguation of identical `HTTP 200 []` on invalid station vs empty window,
  and live pacing/throttling checks.
- **Steps 5–8 ([#1441](https://github.com/RivRetrieve/RivRetrieve/issues/1441)–[#1444](https://github.com/RivRetrieve/RivRetrieve/issues/1444)):**
  Provider integration on `port/de-niwis`, stratified verification across
  German jurisdictions (evaluating `CAMELS-DE` and/or `E-STREAMS` for bounded
  observational comparison), user documentation (`docs/providers/de_niwis.md`),
  and Step 8 manual review by `@thiagovmdon` before merging `port/de-niwis`
  into `main` and ticking `#870`.

## Evidence, verification, and handoff

No `de_niwis` record exists yet in the private
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
repository. Follow `verification-evidence`'s own branch and archive-intake
conventions during Step 1:

1. **Mark Step 1 in progress on tracker `#870` when execution starts:** Fetch
   the latest body of [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
   immediately before editing and change only `de_niwis`'s line from `- [ ]` to
   `- [ ] 🚧`, appending a short status note naming `port/de-niwis` and `#1437`
   per [provider-ports.md](../../docs/maintenance/provider-ports.md#keep-the-provider-ports-tracker-current).
2. **Acquire and archive genuine Step 1 originals:** Capture, publish, and
   register manifest-bound originals with receipts in
   `RivRetrieve/verification-evidence` (validated via `python -B -m archive validate`
   and an independent `python -B -m archive fetch` check per the archive README)
   covering:
   - `https://niwis-online.de/robots.txt` (`HTTP 404`), `/env-config.js`, and
     an SPA shell witness (e.g., `/redaktion/seite/215`) documenting why CMS
     JSON endpoints are the verbatim public recordings;
   - verbatim CMS JSON captures of `/api/redaktion/215` (API docs),
     `/api/redaktion/227` (FAQ),
     `/api/redaktion/seitenlink/NUTZUNGSBEDINGUNGEN`, and
     `/api/redaktion/seitenlink/DATENQUELLEN_UND_LIZENZEN`;
   - full `/api/daten/messstelle` JSON substantiating the `700`-station /
     `395` surface-water / `305` groundwater-spring split and exact per-station
     `lizenz` counts;
   - representative `stammdaten`, `abfluss`, and `wasserstand` genuine samples
     across distinct jurisdictions and licence regimes (including a newly
     covered state such as `DETH`, a `cc by-sa 3.0` `DEMV` gauge, the jointly
     operated `cc by-sa 3.0` gauge `DESM_DEXX581000`, a standard `DEXX` federal
     gauge, and a witness of the `/messstelle` vs `/wasserstand` availability
     mismatch such as `DESM_DETH252401`);
   - boundary and error witnesses: `GET /api/daten/abgeleiteteGroesse` (no
     query parameters; excluded derived indicators), `/api/daten/wassertemperatur`
     (`HTTP 404`), missing `von` (`HTTP 400`), invalid station on `/stammdaten`
     (`HTTP 404`) and `/abfluss` (`HTTP 200 []`), and a pre-1991 empty window
     (`HTTP 200 []`).
   - If live `/api/daten/messstelle` counts drift slightly on capture day under
     the same open licence regimes, record the actual retained counts and note
     the delta against the 2026-12-20 probe; pause and escalate to the
     maintainer only on a material contradiction (such as a newly restrictive or
     non-open licence, or a blocked route).
3. **Create the single continuing private research record:** Author
   `research/de-niwis-source-access.md` in `RivRetrieve/verification-evidence`,
   strictly scoped to Step 1 (verified publisher and access facts, `robots.txt`,
   settled scope and exclusions, verbatim German licence and attribution
   excerpts including the `/messstelle` vs prose-card discrepancy, dated live
   checks, corrections/confirmations against `#1375`, and material unknowns
   with downstream impacts). Later Efforts extend this same file rather than
   creating parallel records.
4. **Public handoff:** Once the retained Step 1 originals are published and
   merged alongside `research/de-niwis-source-access.md` in
   `RivRetrieve/verification-evidence` and substantiate every source, access,
   terms, and scope claim above, post a concise, safe public handoff summary on
   [#1437](https://github.com/RivRetrieve/RivRetrieve/issues/1437) (keeping
   private originals out of public issues and this repository), mark `#1437`
   complete (closed), and ensure `#870` stays `- [ ] 🚧` (not ticked until
   Step 8 merges into `main`).

Step 1 is complete when the manifest-bound Step 1 originals and continuing
private research record in `RivRetrieve/verification-evidence` substantiate every
source, access, terms, and scope claim above, `#870` is current, and the safe
public handoff summary is posted on `#1437`. Stop at the Step 1 handoff; do not
begin Steps 2–7.
