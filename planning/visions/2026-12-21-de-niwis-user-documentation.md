# Germany (Nationwide): BfG/LAWA NIWIS (`de_niwis`) — user documentation

Write complete, live-verified user documentation for the Germany BfG/LAWA
NIWIS (`de_niwis`) provider on **`port/de-niwis`** (never `main`), replacing
the Step 5 stub in `docs/providers/de_niwis.md` and wiring `de_niwis` into
repository documentation navigation (`mkdocs.yml` and `docs/README.md`).

Verified completion of the Step 7 work below completes
[#1443](https://github.com/RivRetrieve/RivRetrieve/issues/1443), Step 7 of
[Program #1375](https://github.com/RivRetrieve/RivRetrieve/issues/1375)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 7 of the provider-port guide](../../docs/maintenance/provider-ports.md#7-user-documentation),
[docs/AGENTS.md](../../docs/AGENTS.md), and the completed Steps 1–6 visions on
`port/de-niwis`:
- [Step 1: source, scope and access](2026-12-20-de-niwis-source-scope-and-access.md) ([#1437](https://github.com/RivRetrieve/RivRetrieve/issues/1437))
- [Step 2: station catalogue and metadata](2026-12-20-de-niwis-station-catalogue-and-metadata.md) ([#1438](https://github.com/RivRetrieve/RivRetrieve/issues/1438))
- [Step 3: series identity and physical meaning](2026-12-20-de-niwis-series-identity-and-physical-meaning.md) ([#1439](https://github.com/RivRetrieve/RivRetrieve/issues/1439))
- [Step 4: retrieval behavior](2026-12-20-de-niwis-retrieval-behavior.md) ([#1440](https://github.com/RivRetrieve/RivRetrieve/issues/1440))
- [Step 5: provider integration](2026-12-21-de-niwis-provider-integration.md) ([#1441](https://github.com/RivRetrieve/RivRetrieve/issues/1441))
- [Step 6: verification](2026-12-21-de-niwis-verification.md) ([#1442](https://github.com/RivRetrieve/RivRetrieve/issues/1442))

Target **`port/de-niwis`** as the base branch for the Step 7 PR (**never
`main`**). Keep private evidence paths, local benchmark file paths, and
internal verification machinery out of public user documentation.

## Scope boundaries and exclusions

- **In scope for Step 7 (`#1443`):**
  - Replace the Step 5 stub in `docs/providers/de_niwis.md` with the complete,
    live-verified provider guide matching existing provider pages
    (`docs/providers/it_bolzano.md`, `docs/providers/de_pegelonline.md`) and
    `docs/AGENTS.md`.
  - Add `de_niwis` to `mkdocs.yml` (`nav -> Providers`) and `docs/README.md`
    (`## Providers`).
  - Optionally add a concise one-line note beneath the `README.md` Providers
    table pointing to `https://rivretrieve.github.io/providers/de_niwis/` for
    multi-licence attribution and overlap with `de_pegelonline` (keeping all
    `README.md` links absolute `https://` for PyPI compatibility).
- **Already current on `port/de-niwis` (no unnecessary churn):**
  - `docs/station-metadata.md`, `docs/request-policies.md`,
    `docs/_generated/reference-tables.md`, `docs/scripts/coverage_map.py`, and
    the `README.md` provider table already include `de_niwis` (`395` stations,
    `Open`, thirty-two providers). Leave them unchanged unless generator
    `--check` scripts report drift.
  - `docs/assets/coverage-map.png` renders binary implemented vs planned
    country status (`DEU` is already green from `de_pegelonline`); do not
    regenerate an unchanged binary PNG.
- **Explicitly deferred to Step 8 (`#1444`):**
  - Alignment with `main`, opening a PR into `main`, ticking `#870` `[x]`, and
    manual review remain Step 8 (`#1444`). Leave `#1444` open and untouched.

## Settled documentation content and structure

### 1. Style and contract requirements (`docs/AGENTS.md` & `provider-ports.md`)

- Write in a factual, explanatory voice for hydrologists with basic Python
  knowledge.
- **No em dashes** (`—`). Use a sentence break, comma, parentheses, or
  connecting word instead.
- **No rhetorical contrastive negation** (such as "not merely X, but Y"). State
  facts directly; keep factual negatives only for real limitations or likely
  misunderstandings.
- **No internal verification mechanics** (receipt internals, `verify.py`
  cohorts, catalogue-counting procedures, or local paths). Document only
  verified, delivered user-facing behavior.
- Keep the opening summary table's `Request policy` row directly after
  `Credentials` with the one-line publisher access-bound fact,
  `` `rr.policy("de_niwis")` ``, and a link to
  `[Policies by provider](../request-policies.md#policies-by-provider)`. Do not
  repeat RivRetrieve's operating-recommendation defaults
  (`minimum_interval_seconds`, `max_in_flight`, or default chunk size) in
  provider body prose.
- Use the verbatim six-column table header under `## What you can retrieve`:
  ```markdown
  | Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
  ```

### 2. Required sections in `docs/providers/de_niwis.md`

1. **Opening summary table** (removing the Step 5 "Port in progress" banner):
   Provider (`de_niwis`), Country (`Germany`), Published by (BfG on behalf of
   LAWA and participating federal/state authorities), Read from (`niwis-online.de/api/daten`),
   Quantities (`Discharge, stage`), Stations in the catalogue (`395` curated
   surface-water gauges across 15 German jurisdictions), Station metadata
   (linking `../station-metadata.md#fields-by-provider`), Credentials (`None`),
   Request policy (exact contract above), Licence stated by the publisher
   (per-station open licences exposed via `rr.metadata(..., extra=True)`), and
   Agency documentation links.
2. **Live-verified practical example:**
   - Retrieve a finalized multi-day window via `rr.find` + `rr.fetch(..., cache="bypass")`
     (for example `DESM_DEXX2790010`, *Rees* on the *Rhein*, `quantity="discharge"`)
     and paste the exact output checked live on the implementation date,
     explaining the informational `provenance.license_not_established` and
     `provenance.citation_not_established` issues (per-station licensing is
     carried in station metadata rather than a single provider-wide licence)
     and noting that a successful example does not guarantee continuous
     coverage across all gauges or dates.
   - Include a concise second snippet showing how users inspect `-777` sentinel
     `flag` annotations (`rr.annotations(result, schema="de_niwis.daily_observations")`
     and `result.to_polars(annotations=True)`) and per-station licence /
     authority attributes (`rr.metadata(selection, extra=True)`).
3. **`## Who measures, and who publishes`:**
   - BfG (*Bundesanstalt für Gewässerkunde*, Referat M1, Koblenz) operates
     NIWIS on behalf of LAWA (*Bund/Länder-Arbeitsgemeinschaft Wasser*) and
     participating federal and state authorities: WSV Federal (`DEXX`) plus
     14 German *Länder* (`DEBB`, `DEBE`, `DEBW`, `DEBY`, `DEHE`, `DEMV`,
     `DENI`, `DENW`, `DERP`, `DESH`, `DESL`, `DESN`, `DEST`, `DETH`).
   - Packaged catalogue scope: `395` curated surface-water gauges out of `700`
     total NIWIS stations; `305` groundwater and spring stations and derived
     low-water/drought indicators are excluded.
   - Station ID format: `DESM_<landcode><local_code>`, including dotted
     Mecklenburg-Vorpommern IDs such as `DESM_DEMV04803.5`.
   - **Overlap with `de_pegelonline` and regional portals:** explain clearly
     that `de_niwis` serves multi-decade (`1991` to present) daily means
     across a curated nationwide 395-gauge subset spanning WSV Federal plus
     14 *Länder*, whereas `de_pegelonline` (the other German provider in
     RivRetrieve) serves high-resolution sub-daily telemetry over a rolling
     ~31-day window on federal waterways, and external state agency portals
     may publish denser local station networks or higher-frequency records.
     Series remain separate across providers.
4. **`## What you can retrieve`:**
   - Exact six-column table covering:
     - `discharge` | `abfluss` | `P1D` | `mean` | `m³/s` | `m3/s` (`390/395` stations confirmed available; the `5` remaining `DEXX` gauges carry `availability="unknown"`, so `rr.find(provider="de_niwis", quantity="discharge")` returns all `395` stations and those `5` return `OutcomeStatus.UNRESOLVED` on empty responses)
     - `stage` | `wasserstand` | `P1D` | `mean` | `cm` | `m` (`395/395` stations available; divided by 100; `vertical_reference="gauge_zero"` with `16` verbatim German `hoehensystem` datums preserved on `rr.series(...)`)
   - Missing-value sentinel (`-777.0`) vs genuine negative stage: NIWIS encodes
     missing daily values as `-777.0` accompanied by a non-null `flag`
     (`Fehlwert`, `BfGAdded`, or `BfGUnplausibel`). RivRetrieve masks `-777.0`
     from `result.data` while preserving genuine negative stage readings (for
     example down to `-0.15 m` / `-15.0 cm` at `DESM_DEBB5873301`).
   - Observation annotations (`de_niwis.daily_observations`): exposes every
     returned daily slot (`measured=True` for measured rows with `flag=None`,
     `measured=False` for unmeasured `-777.0` slots with the verbatim source
     `flag`). Joining with `result.to_polars(annotations=True)` attaches `flag`
     to measured rows; inspect `rr.annotations(result, schema="de_niwis.daily_observations")`
     to see unmeasured sentinel days.
   - Mixed validation status: NIWIS transmits daily means aggregated by
     federal/state authorities as *teilweise Rohdaten* (mixing validated
     historical values and recent provisional readings) without a per-row
     validation flag, so `variant` stays unset; users requiring strictly
     finalized records should account for recent provisional revisions.
   - Format v4 station metadata: `station_name` (`name`), `water_body_name`
     (`gewaesser`), `drainage_area_km2` (`ezgGroesse`, `km²`), `elevation_m`
     (`hoehePnp`, gauge-zero altitude in metres, not ground elevation) paired
     with verbatim `elevation_datum` (`hoehensystem`), coordinates published
     verbatim with `crs="unknown"` because NIWIS does not declare a coordinate
     reference system, and 10 extra columns (`landcode`, `lizenz`,
     `institution`, `betreiber`, `urlInstitution`, `urlBetreiber`,
     `urlMessstelle`, `gkz`, `lageGewaesser`, `bemerkung`) via
     `rr.metadata(selection, extra=True)`.
5. **`## Time, time zones and availability`:**
   - Daily records start on **`1991-01-01`** and typically publish through
     yesterday (`T-1`).
   - NIWIS returns ISO calendar dates (`YYYY-MM-DD`) without declaring a time
     zone or daily aggregation window boundary; RivRetrieve therefore keeps
     `time_zone="unknown"` and `rr.to_utc(result)` refuses conversion.
   - Publisher per-request cap: NIWIS caps any single response at **15,000**
     observations sorted newest-first; RivRetrieve automatically splits longer
     requests below that cap (inspect with `rr.policy("de_niwis")` and
     `../request-policies.md`).
   - Empty and lagging responses: an empty JSON array (`[]`) or an omitted
     prefix/tail on a lagging gauge (for example recent dates not yet
     transmitted by a state authority) stays `OutcomeStatus.UNRESOLVED` so
     RivRetrieve does not cache it as permanently empty; a window containing
     only `-777.0` sentinel rows returns `OutcomeStatus.EMPTY` with its
     `flag` annotations preserved.
6. **`## Terms and citation`:**
   - Include verbatim German quotes from NIWIS `NUTZUNGSBEDINGUNGEN` and
     `DATENQUELLEN_UND_LIZENZEN` with unofficial English translations.
   - Present the per-jurisdiction multi-licence breakdown (`dl-zero-de/2.0`,
     `dl-by-de/2.0` / `dl-de/by-2-0`, `cc-by/4.0`, and ShareAlike
     **`cc by-sa 3.0`** on `10` gauges: all `9` `DEMV` gauges plus jointly
     operated `DESM_DEXX581000`), reminding users to inspect per-station
     `lizenz` and `institution` via `rr.metadata(selection, extra=True)` and
     noting transparently that several state prose cards on NIWIS's website
     list `CC BY 2.0` where `/messstelle` reports `dl-zero-de/2.0` or
     `dl-by-de/2.0` (all open licences permitting reuse and redistribution).
   - Provide an explicitly labelled **suggested citation** (not a publisher
     template) naming BfG/LAWA NIWIS and the originating authority
     (`institution`).
7. **`## Sources`:**
   - Checked NIWIS portal, API docs (`/redaktion/seite/215`), FAQ
     (`/redaktion/seite/227`), terms (`NUTZUNGSBEDINGUNGEN`), and data sources
     / licences (`DATENQUELLEN_UND_LIZENZEN`) URLs, plus links to the private
     verification archive and Program `#1375`.

### 3. Navigation and index updates

- `mkdocs.yml`: add `- Germany (BfG / LAWA NIWIS): providers/de_niwis.md` in
  alphabetical order directly above `- Germany (PEGELONLINE): providers/de_pegelonline.md`.
- `docs/README.md`: add `- [Germany (Nationwide): BfG / LAWA NIWIS](providers/de_niwis.md)`
  directly above `- [Germany: PEGELONLINE](providers/de_pegelonline.md)`.
- `README.md`: optional single-sentence pointer under the Providers table
  referencing `https://rivretrieve.github.io/providers/de_niwis/` (absolute URL).

## Verification, acceptance, and reconciliation

1. Run the documented Python snippets live against NIWIS and confirm outputs
   match the printed blocks verbatim.
2. Run offline checks on `port/de-niwis`:
   - `uv run pytest -q --logic-only tests/test_documentation.py tests/test_reference_contracts.py tests/test_coverage_map.py`
   - `uv run ruff check`, `uv run python scripts/generate_reference.py --check`,
     `uv run python docs/scripts/metadata_fields.py --check`
   - `mkdocs build --strict` if site build prerequisites (`assets/station-explorer`)
     are present or via dry validation of `mkdocs.yml` nav entries.
3. Open a PR targeting **`port/de-niwis`** (never `main`, neutral `Refs #1443, #1375`,
   `closingIssuesReferences: []`), obtain independent review (`Gemini Hydrogen (High)`),
   repair any findings, confirm `Check Lockfile` is green, and squash-merge
   into `port/de-niwis`.
4. Fast-forward `port-de-niwis`, comment on and close `#1443` (`completed`),
   and update `#870` `de_niwis` progress note to
   `Steps 1–7 complete on port/de-niwis; awaiting Step 8 manual review #1444`
   (keeping `- [ ] 🚧` unticked and leaving Step 8 `#1444` open as the manual-review
   stop gate). Clean up disposable Step 7 worktrees and temporary files.
