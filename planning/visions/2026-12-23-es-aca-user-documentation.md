# Spain (Catalonia): ACA Internal River Basins (`es_aca`) — user documentation

Complete Step 7 (*User documentation*) of the `es_aca` provider port on
**`port/es-aca`**: replace the Step 2–3 catalogue-only stub in
`docs/providers/es_aca.md` with a complete, live-verified user-facing provider
guide, add the missing `es_aca` provider index entry to `docs/README.md`, add a
concise regional-scope note to `README.md`, and regenerate
`docs/assets/coverage-map.png` so Spain renders as implemented on `port/es-aca`.

Verified completion of the Step 7 work below completes
[#1557](https://github.com/RivRetrieve/RivRetrieve/issues/1557), Step 7 of
[Program #542](https://github.com/RivRetrieve/RivRetrieve/issues/542) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 7 of the provider-port guide](../../docs/maintenance/provider-ports.md#7-user-documentation),
[documentation guidelines](../../docs/AGENTS.md), and the prior `es_aca`
visions:
[Step 1](2026-12-22-es-aca-source-scope-and-access.md) ([#1551](https://github.com/RivRetrieve/RivRetrieve/issues/1551)),
[Step 2](2026-12-22-es-aca-station-catalogue-and-metadata.md) ([#1552](https://github.com/RivRetrieve/RivRetrieve/issues/1552)),
[Step 3](2026-12-22-es-aca-series-identity-and-physical-meaning.md) ([#1553](https://github.com/RivRetrieve/RivRetrieve/issues/1553)),
[Step 4](2026-12-22-es-aca-retrieval-behavior.md) ([#1554](https://github.com/RivRetrieve/RivRetrieve/issues/1554)),
[Step 5](2026-12-22-es-aca-provider-integration.md) ([#1555](https://github.com/RivRetrieve/RivRetrieve/issues/1555)),
and [Step 6](2026-12-22-es-aca-verification.md) ([#1556](https://github.com/RivRetrieve/RivRetrieve/issues/1556)).

In `RivRetrieve/RivRetrieve`, target **`port/es-aca`** as the base branch for
all PRs in Steps 1–7 (**never `main`**). No `RivRetrieve/verification-evidence`
changes are required for Step 7.

## Inherited state on `port/es-aca` (`16982075`)

- `es_aca` is fully implemented, registered as a live provider (`91` `EA*` river
  gauging stations, `310` empirical station-product pairs across 4 products),
  and certified by controlled `verify.py` execution against clean merged
  revisions (Step 6, `#1556`).
- Already updated on `port/es-aca` in Steps 2–5:
  - `mkdocs.yml` includes `Spain (Catalonia, ACA): providers/es_aca.md`.
  - `README.md` includes the `Spain (Catalonia)` / `es_aca` (`91` stations,
    `Open`) row, updated provider/country counts (`thirty-two different
    providers in twenty-nine countries`), and removed Spain from *Countries
    coming soon*.
  - `docs/scripts/coverage_map.py` maps `"es_aca": "ESP"`.
  - Generated tables in `docs/station-metadata.md`, `docs/request-policies.md`,
    and `docs/_generated/reference-tables.md` are synced and passing checks.
- Remaining Step 7 gaps on `port/es-aca`:
  - `docs/providers/es_aca.md` is still the Step 2–3 catalogue-only stub
    (states retrieval stages are not yet implemented, contains an em dash, and
    lacks the full shared provider-page layout and live-verified example).
  - `docs/README.md` omits `es_aca` under `## Providers`.
  - `README.md` lacks a concise footnote below the providers table noting that
    `es_aca` covers Catalonia's internal river basins and linking to the
    provider guide.
  - `docs/assets/coverage-map.png` still reflects pre-`es_aca` `main` (Spain
    still appears in orange stripes instead of solid green).

## Required deliverables

### 1. Replace `docs/providers/es_aca.md` with the complete provider guide

Follow `docs/AGENTS.md` and `docs/maintenance/provider-ports.md#7-user-documentation`
strictly: write in factual, plain hydrology prose, use **no em dashes**
anywhere in the page, avoid rhetorical contrastive negation (`not merely X, but
Y`), leave internal verification/receipt/catalogue-counting mechanics out of
user prose, and reuse the shared provider-page layout verbatim (compare recent
pages such as `docs/providers/it_bolzano.md` and `docs/providers/it_piemonte.md`).

1. **Opening summary table** (immediately after `[Documentation index](../README.md) · [Usage](../usage.md)`):
   - `Provider`: `` `es_aca` ``
   - `Country`: `Spain (Catalonia)`
   - `Published by`: `Agència Catalana de l'Aigua (ACA), Generalitat de Catalunya`
   - `Read from`: Generalitat de Catalunya Socrata Open Data portal (`analisi.transparenciacatalunya.cat` views `hprm-xuw7`, `mmzz-keb8`, `9evs-b5nk`) and ACA OGC WFS (`sig.gencat.cat/ows/AIGUA/wfs` layer `AIGUA:AIGUA_XARXES_CONTROL_AUTO`)
   - `Quantities`: `Discharge, stage`
   - `Stations in the catalogue`: `91` `EA*` river gauging stations (`310` empirical station-product pairs). Note that availability depends on station, quantity, and period.
   - `Station metadata`: Concise summary of populated core (`station_name`) and extra WFS fields, noting null `water_body_name`, `elevation_m`, and `drainage_area_km2`, and linking to `[Fields by provider](../station-metadata.md#fields-by-provider)`.
   - `Credentials`: `None`
   - `Request policy` (directly after `Credentials`): State the one-line publisher fact (`analisi.transparenciacatalunya.cat/robots.txt` declares `Crawl-delay: 1`), the offline call `` `rr.policy("es_aca")` ``, and the link `[Policies by provider](../request-policies.md#policies-by-provider)`. Do not repeat RivRetrieve's operating-recommendation defaults (`minimum_interval_seconds`, `max_in_flight`, window chunk sizes, or generic quota-wait mechanics).
   - `Licence stated by publisher`: Note that Socrata sets `licenseId: "SEE_TERMS_OF_USE"` (no short licence identifier; `provider.license` is null) and reuse is governed by Generalitat de Catalunya *Avís legal* and *Llicència oberta d'ús d'informació - Catalunya* (Law 37/2007) with mandatory source attribution, last update date, and no sublicensing.
   - `Agency documentation`: Official checked links to ACA, Dades Obertes Llicències, Avís legal, the Socrata view pages, and the ACA WFS `DescribeFeatureType` endpoint.

2. **Verified practical example** (directly after the opening summary table):
   - Show a clean, runnable retrieval at `EA089` (*Aforament - Qualitat - Fogars de la Selva (Can Simó)*, La Tordera basin) using `rr.find(provider="es_aca", station="EA089", quantity="discharge", frequency="P1D")` and `rr.fetch(..., cache="bypass")` over a short validated daily window (for example `2018-05-15` to `2018-05-20`, or a recent validated window checked live during Step 7 implementation).
   - Print a compact CSV preview via `result.to_polars(annotations=True).select("time", "time_zone", "value", "unit", "nivell_qualitat")`, plus `result.data.height` and `[(issue.severity, issue.code) for issue in result.issues]`.
   - Run the exact snippet live against ACA Socrata during Step 7 implementation so the printed output block matches verbatim, record the check date, explain `time_zone="unknown"`, `nivell_qualitat`, `cache="bypass"`, and any informational provenance issue, and note that a successful example does not guarantee continuous coverage across other stations or periods. Link to `[Usage](../usage.md)` for general selection and caching.

3. **`## Who measures, and who publishes`:**
   - Explain ACA (*Agència Catalana de l'Aigua*, Generalitat de Catalunya) and its Socrata Open Data portal + OGC WFS service, with no credentials or registration required.
   - Clarify the geographic and institutional boundary: `es_aca` covers Catalonia's internal river basins (*Conques Internes de Catalunya*) plus three non-overlapping ACA-operated gauges on the Riu de Siurana (`EA041`, `EA111`, `EA112`), distinct from Spain's inter-community river basins (such as the main Ebro basin) monitored by MITECO/CEDEX (tracked separately in `#341`).
   - Summarize the packaged catalogue (`91` `EA*` river gauging stations reconciled 1:1 with ACA OGC WFS, coordinates transformed from `EPSG:25831` to `EPSG:4326`), including the `20` composite `EA*_*` river-gauge codes, `2` `Qualitat Superficials` stations publishing river discharge/stage, and retired `EA072a`, while excluding `E01`–`E18` reservoir stations.

4. **`## What you can retrieve`:**
   - Use the **exact** required table header verbatim:

     ```markdown
     | Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
     ```

   - Cover all four products across the three admitted Socrata views (`hprm-xuw7` for `daily_discharge` and `daily_stage`; unified `mmzz-keb8` 1996–2009 + `9evs-b5nk` 2010–2019 for `5min_discharge` and `5min_stage`), with `P1D` / `Mean` for daily products, `PT5M` / `Unknown` for 5-minute products, source units `m³/s` and `m`, and returned units `m3/s` and `m` (no numerical rescaling).
   - Explain **1:N `variant=codi_variable` separation**: every published `codi_variable` remains a distinct series so parallel channels or derivations are never merged silently (give concrete examples: `EA012` main channel `4140593` vs. fish ladder `4140594`, and `EA066_C4066` / `EA078_C4078` river vs. combined river+canal total). Explain that continuous `_BDX` 5-minute series keep one unified identity across the `2009-12-31` / `2010-01-01` split between `mmzz-keb8` and `9evs-b5nk`.
   - Explain **data preservation and raw-value caveats**: stage vertical reference and datum are unstated by ACA; RivRetrieve preserves every published row verbatim in source order without deduplicating or filtering, including exact duplicate rows in `hprm-xuw7`, co-published multi-revision (`NQ_REV0`/`NQ_REV1`) or differing-value duplicate timestamps in `9evs-b5nk` (such as `EA026`), negative local stages, and extreme raw outliers; users should inspect `nivell_qualitat` and apply study-appropriate quality control.
   - Explain **explicit scope exclusions** clearly:
     - `3yr3-vq6y` (2020–present 5-minute Socrata view) is excluded because clean values and 1000× inflated values coexist under identical `m³/s` and `m` unit labels across stations, variables, and dates without any distinguishing column, making silent rescaling unsafe. Direct users needing post-2019 ACA data to the daily products (`hprm-xuw7`).
     - Deprecated view `2bwe-vgpr`, reservoir stations (`E01`–`E18`), groundwater/piezometer data, meteorological variables, river water temperature (not published on Socrata; separate analytical quality network in ACA's SDIM portal), and ACA's SDIM portal (pre-2000 daily archive) are outside v1 scope.
   - Keep **station metadata** prose to one short caveat paragraph directing readers to `rr.metadata_fields("es_aca")` and `[Fields by provider](../station-metadata.md#fields-by-provider)`: note that `water_body_name` and `elevation_m` are null (not published separately by Socrata or WFS), and that `Superfície de conca drenada` (populated on 90/91 stations, null on `EA072a`) stays as an extra column with `source_unit=None` rather than core `drainage_area_km2` because ACA's WFS leaves `COD_UNIDAD_MEDIDA` null and does not explicitly declare `km²`. Do not hand-duplicate the generated field glossary.

5. **`## Source annotations`:**
   - Document the declared observation-level annotation schema `es_aca.quality` and its field `nivell_qualitat` (`String`), listing ACA's four published `NQ_ATOM` validation codes (`NQ_REV1` validated data, `NQ_CEDEX` manual hydrological yearbook data, `NQ_MAN` manual/direct measurement, `NQ_REV0` unreviewed automatic data) plus `null` when omitted by ACA.
   - State that RivRetrieve preserves `nivell_qualitat` verbatim without ranking or filtering rows, and show how users inspect and join it (`rr.annotations(result)`, `result.to_polars(annotations=True)`, `result.to_pandas(annotations=True)`), linking to `[Usage](../usage.md#source-annotations)`.

6. **`## Time, time zones and availability`:**
   - State that `time_zone` is `"unknown"` on both daily and 5-minute products because ACA does not publish whether timestamps are UTC or `Europe/Madrid` local time, nor the daily aggregation boundary (`day_definition="unknown"`).
   - Note that 5-minute records occasionally carry clock-jittered minute timestamps (for example `00:01` at `EA101`), preserved verbatim without rounding.
   - State archive reach and limits: daily records (`hprm-xuw7`) span `2000-01-01` to present (updated daily); 5-minute records span `1996-01-01` through `2019-12-31` across `mmzz-keb8` and `9evs-b5nk`, and 5-minute requests wholly before `1996-01-01` or after `2019-12-31` return empty results (`NO_MATCH` on fresh queries, or `EMPTY` for previously cached concrete series).
   - Distinguish missing observations, empty windows, and failed requests accurately: ACA omits rows for missing timestamps across all three admitted views (zero `valor IS NULL` rows exist; any unexpected `null`, blank, or non-finite `valor` is rejected fail-closed as `source.unsupported_structure` rather than emitted as a `null` observation float, whereas `nivell_qualitat` annotations may be `null`), distinct from empty windows (`NO_MATCH` / `EMPTY`) and failed requests. Briefly summarize `cache="bypass"`, `cache="reuse"`, and `cache="refresh"` (linking to `[Usage](../usage.md)`).

7. **`## Terms and citation`:**
   - Quote the verified verbatim Catalan reuse and attribution excerpts from Generalitat de Catalunya's *Avís legal* (`web.gencat.cat/ca/avis-legal`) and *Llicència oberta d'ús d'informació - Catalunya* (`web.gencat.cat/ca/generalitat/dades-indicadors/dades-obertes/llicencies`, Law 37/2007).
   - Provide a clear plain-English explanation: free, non-exclusive worldwide reuse and derivative works are permitted subject to mandatory source attribution, stating the last update date, not altering or distorting content meaning, and no sublicensing. Explain that `provider.license` is `null` because Socrata metadata sets `licenseId: "SEE_TERMS_OF_USE"` without a short licence identifier.
   - Provide a clearly labeled **suggested citation** (explicitly noting it is composed by RivRetrieve to match Generalitat's attribution template, not an official verbatim citation string from ACA):

     > Generalitat de Catalunya. Departament de Territori, Habitatge i Transició Ecològica. Agència Catalana de l'Aigua (ACA). *Cabal i nivell dels rius* (Dades Obertes de Catalunya, `analisi.transparenciacatalunya.cat`). Last updated [date]; retrieved via RivRetrieve on [date], station [station_id].

8. **`## Sources`:**
   - List the checked official publisher URLs (ACA home, Socrata views `hprm-xuw7`, `mmzz-keb8`, `9evs-b5nk`, ACA WFS `DescribeFeatureType`, *Dades Obertes Llicències*, and *Avís legal*) with the check date.
   - Note that station and pair counts (`91` stations, `310` station-product pairs) describe the packaged catalogue snapshot, that the example output reflects a live check on the stated date and does not guarantee continuous coverage, and link to `#542` and the [private verification archive](https://github.com/RivRetrieve/verification-evidence#readme).

### 2. Update `docs/README.md`

- Add `- [Spain (Catalonia): Agència Catalana de l'Aigua (ACA)](providers/es_aca.md)` in alphabetical order under `## Providers` (between Slovenia and Switzerland).

### 3. Add concise regional-scope note in `README.md`

- Add one concise sentence under the providers table (alongside the existing notes for `ar_ina`, `at_ehyd`, and `si_arso`) noting that `es_aca` covers Catalonia's internal river basins and linking to `https://rivretrieve.github.io/providers/es_aca/` (using an absolute HTTPS URL so `test_readme_links_work_outside_the_repository` passes for PyPI).

### 4. Regenerate `docs/assets/coverage-map.png`

- Run `uv run python docs/scripts/coverage_map.py --out docs/assets/coverage-map.png` (using the `port/es-aca` checkout) so Spain renders as implemented in `docs/assets/coverage-map.png`, matching `docs/scripts/coverage_map.py` and `README.md`.

## Verification and acceptance criteria

Before merging the Step 7 PR to **`port/es-aca`**:

1. **Live practical example verification:** Execute the exact Python snippet in `docs/providers/es_aca.md` live against ACA Socrata from the `port/es-aca` worktree and confirm the printed output matches the documented `Output:` block verbatim.
2. **Documentation & contract suites:**
   - `pytest -q --logic-only tests/test_documentation.py tests/test_reference_contracts.py` passes (covering local links, fragment anchors, Python block syntax, absolute README links, `Request policy` opening table contract, and synced generated reference/metadata/policy tables).
   - `python scripts/generate_reference.py --check` and `python docs/scripts/metadata_fields.py --check` pass.
   - `mkdocs build --strict` succeeds cleanly (using temporary local station-explorer preview assets if required by `docs/hooks.py`, removing any untracked build or temporary preview files before commit).
3. **Prose & visual inspection:**
   - Confirm zero em dashes (`—`) and zero rhetorical contrastive negations in `docs/providers/es_aca.md`.
   - Visually inspect regenerated `docs/assets/coverage-map.png` to confirm Spain renders in solid green (`#127B8C`, implemented) and the map renders cleanly with no artifacts.
4. **Independent review & PR hygiene:**
   - Open PR targeting **`port/es-aca`** (never `main`) with neutral `Refs #1557, #542` (no `Closes`/`Fixes`/`Resolves`).
   - Pass independent review, verify CI checks and `closingIssuesReferences == []`, squash-merge to `port/es-aca`, verify merged target state, remove disposable worktree/local branch, and close **`#1557`** as `COMPLETED` (leaving `#542` and `#870` open and stopping before Step 8 `#1558`).

## Scope boundaries and exclusions

- Do not modify `src/` provider code, packaged catalogue artifacts, or `RivRetrieve/verification-evidence` unless a genuine factual discrepancy is uncovered between code and documentation.
- Do not target `main` or open the Step 8 final review PR (`#1558`).
- Do not modify Program `#542` or tracker `#870` status during Step 7.
