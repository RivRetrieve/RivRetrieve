# Italy (Lombardy) `it_lombardia` — Step 7: User documentation

- **Program:** [RivRetrieve/RivRetrieve#1305](https://github.com/RivRetrieve/RivRetrieve/issues/1305) (tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Effort issue:** [RivRetrieve/RivRetrieve#1699](https://github.com/RivRetrieve/RivRetrieve/issues/1699) (*Italy (Lombardy) port: 7. User documentation*)
- **Completion scope:** Verified completion of the Step 7 deliverables on `port/it-lombardia` below completes Effort `#1699` (marking `#1699` closed only); publishing this vision alone does not. Program `#1305` remains open and `#870` remains `- [ ] 🚧` until Step 8 (`#1700`) final manual review and merge to `main`.
- **Target branch:**
  - `RivRetrieve/RivRetrieve`: **`port/it-lombardia`** (never `main`; zero shared-engine edits). `port/it-lombardia` currently stands at `ffa7346b` (Step 6 PR `#1792`).
- **Prior completed Efforts:**
  - Step 1 (`#1693`, closed): [planning/visions/2026-12-30-it-lombardia-source-scope-and-access.md](2026-12-30-it-lombardia-source-scope-and-access.md) (PR `#1703`), `RivRetrieve/verification-evidence#320`.
  - Step 3 (`#1695`, closed): [planning/visions/2026-12-30-it-lombardia-series-identity-and-physical-meaning.md](2026-12-30-it-lombardia-series-identity-and-physical-meaning.md) (PR `#1739`), `RivRetrieve/verification-evidence#328`, `RivRetrieve/RivRetrieve#1749`.
  - Step 2 (`#1694`, closed): [planning/visions/2026-12-30-it-lombardia-station-catalogue-and-metadata.md](2026-12-30-it-lombardia-station-catalogue-and-metadata.md) (PR `#1756`), `RivRetrieve/verification-evidence#335`, `RivRetrieve/RivRetrieve#1762`.
  - Step 4 (`#1696`, closed): [planning/visions/2026-12-31-it-lombardia-retrieval-behavior.md](2026-12-31-it-lombardia-retrieval-behavior.md) (PR `#1766`), `RivRetrieve/verification-evidence#338`, `RivRetrieve/RivRetrieve#1768`.
  - Step 5 (`#1697`, closed): [planning/visions/2026-12-31-it-lombardia-provider-integration.md](2026-12-31-it-lombardia-provider-integration.md) (PR `#1785`), `RivRetrieve/RivRetrieve#1787`.
  - Step 6 (`#1698`, closed): [planning/visions/2026-12-31-it-lombardia-verification.md](2026-12-31-it-lombardia-verification.md) (PR `#1789`), `RivRetrieve/verification-evidence#342`, `RivRetrieve/RivRetrieve#1792`.
- **Reference guides:** Follow [Step 7 of the provider-port guide](../../docs/maintenance/provider-ports.md#7-user-documentation), [documentation guidelines](../../docs/AGENTS.md), and existing provider pages such as [docs/providers/es_aca.md](../../docs/providers/es_aca.md) and [docs/providers/it_piemonte.md](../../docs/providers/it_piemonte.md).

---

## 1. Objective and Why It Matters

Publish clear, verified user-facing documentation for `it_lombardia` on `port/it-lombardia` and bring the MkDocs site, `README.md`, coverage map, and all generated reference, station-metadata, and request-policy tables into full parity with the delivered 4-product provider so `tests/test_coverage_map.py` and `tests/test_reference_contracts.py` pass cleanly before Step 8 (`#1700`) manual review.

---

## 2. Inherited Facts on `port/it-lombardia` (`ffa7346b`)

- **Delivered capability:** `it_lombardia` is registered with lazy `LiveStages` across `4` products (`stage_validated`, `discharge_validated`, `stage_live`, `discharge_live`) and `80` active hydrometric stations (`230` station-product pairs: `72` `available` + `8` `unknown` `stage_validated`, `80` `available` `stage_live`, `35` `available` `discharge_validated`, `32` `available` + `3` `unknown` `discharge_live`).
- **Seven Socrata SODA 2.1 observation views** (`https://www.dati.lombardia.it/resource/<view>.json`) + sensor registry `nf78-nj6b`:
  - `stage_validated` (`cm` → canonical `m`, fixed CET `+01:00`, `1998–present`): `xubc-puka` (`1998–2010`), `gsyu-uxt3` (`2011–2020`), `3e8b-w7ay` (`2021–present`).
  - `discharge_validated` (`m3/s`, fixed CET `+01:00`, `1998–present`): `3iu8-z7xf` (`1998–2010`), `rdbp-83r6` (`2011–2020`), `ujnt-2rtf` (`2021–present`).
  - `stage_live` & `discharge_live` (`cm` → `m` and `m3/s`, `statistic="mean"`, `idoperatore='1'`, fixed CET `+01:00`): `647i-nhxk` (observed `~7`-month rolling retention window despite *"nel mese in corso"* portal prose).
  - Note: `#1699`'s initial draft text mentioning *"limited discharge history if no pre-2026 archive exists"* is superseded by Steps 1–4, which discovered and verified all three validated discharge archive views back to `1998-01-01`.
- **Annotation schemas & sentinel semantics:**
  - `it_lombardia.validated_observation` (`stato` numeric quality codes): `stato="7"` (dry bed) retained verbatim as measured; unmeasured quality codes (`160`, `201`, `255`, etc.) masked from `result.data` and preserved as `measured=False` slots in `rr.annotations(result, schema="it_lombardia.validated_observation")`.
  - `it_lombardia.live_observation` (`stato`, `idoperatore`): `-999 cm` (`-9.99 m`) preserved on `stage_live` for measured status codes (`VA`, `VV`, `NI`), `-999` masked as unmeasured on `discharge_live`, and `-9999` and unmeasured status codes (`NA`, `NV`, `NC`, `ND`) masked on both.
- **Credentials & request policy:** Open anonymous access (`required_credentials=()`), optional Socrata app token via `IT_LOMBARDIA_APP_TOKEN` (`X-App-Token` header) unlocking the keyed tier. `www.dati.lombardia.it/robots.txt` declares `Crawl-delay: 1`.
- **Station metadata:** Core `station_name` (`nomestazione`), extra-only `provincia` and `quota` (uncalibrated/no declared unit or vertical datum, so `elevation_m` stays null), core `water_body_name` and `drainage_area_km2` null. Sensor-level free-text `note` entries on 3 stage sensors (`3092`, `22029`, `3062`) are withheld from `station_metadata.parquet` and must be noted in user docs.
- **Dual licensing & provenance behavior:** `nf78-nj6b`, validated stage archives (`xubc-puka`, `gsyu-uxt3`, `3e8b-w7ay`), and live `647i-nhxk` carry `CC0 1.0 Universal`; validated discharge archives (`3iu8-z7xf`, `rdbp-83r6`, `ujnt-2rtf`) carry `Italian Open Data License 2.0 (IODL 2.0)` requiring attribution to ARPA Lombardia. Because licences differ across views, `provider.json` leaves top-level `license` and `citation` null (producing informational `provenance.license_not_established` / `provenance.citation_not_established` issues on `rr.fetch`, while retrieval succeeds normally).
- **Currently failing documentation contracts on `port/it-lombardia` (`ffa7346b`):**
  - `tests/test_coverage_map.py`: `README.md` still says `forty-three` providers (expects `forty-four` and an `it_lombardia` row).
  - `tests/test_reference_contracts.py`: fails via `docs/hooks.py:on_pre_build` running `scripts/generate_reference.py --check` during strict `mkdocs build`, and `test_request_policies_page_renders_all_services` (`line 238`) hardcodes `53` service-policy rows while `it_lombardia.socrata` adds 2 tier rows (`anonymous` and `keyed`), raising the total to `55`.
  - `tests/test_documentation.py`: fails on generated reference/service-policy drift, missing `docs/providers/it_lombardia.md`, and the hardcoded `53`-row service-policy count (`line 271`).

---

## 3. Settled Step 7 Deliverables

### 3.1 Provider Guide (`docs/providers/it_lombardia.md`)

Author `docs/providers/it_lombardia.md` following `docs/AGENTS.md` (factual hydrology voice, **no em dashes**, **no rhetorical contrastive negation**) and `docs/maintenance/provider-ports.md#7-user-documentation` verbatim:

1. **Opening summary table** matching sibling provider pages (`docs/providers/es_aca.md`, `docs/providers/it_piemonte.md`):
   - `Provider`: `` `it_lombardia` ``
   - `Country`: `Italy (Lombardy)`
   - `Published by`: `ARPA Lombardia (Servizio IdroNivoMeteoClima) via Regione Lombardia Open Data`
   - `Read from`: Regione Lombardia Socrata Open Data portal (`www.dati.lombardia.it`, registry `nf78-nj6b` and observation views `xubc-puka`, `gsyu-uxt3`, `3e8b-w7ay`, `3iu8-z7xf`, `rdbp-83r6`, `ujnt-2rtf`, `647i-nhxk`)
   - `Quantities`: `Discharge, stage`
   - `Stations in the catalogue`: `80 active hydrometric stations (230 station-product pairs). Availability depends on station, quantity, and period`
   - `Station metadata`: concise one-line summary (`nomestazione` → `station_name`, extra-only `provincia` and `quota` with unstated unit/datum, null `water_body_name`/`elevation_m`/`drainage_area_km2`) linking `[Fields by provider](../station-metadata.md#fields-by-provider)`
   - `Credentials`: `None (optional IT_LOMBARDIA_APP_TOKEN Socrata app token)`
   - `Request policy` (directly after `Credentials`): `www.dati.lombardia.it/robots.txt` declares `Crawl-delay: 1`, optional keyed tier with `IT_LOMBARDIA_APP_TOKEN`, offline inspection `rr.policy("it_lombardia")`, linking `[Policies by provider](../request-policies.md#policies-by-provider)` (do **not** repeat RivRetrieve's internal operating-recommendation defaults like `minimum_interval_seconds`, `max_in_flight`, `batch_size`, or `180`-day chunking in prose)
   - `Licence stated by publisher`: clear summary of dual `CC0 1.0 Universal` (registry, stage archive, live feed) and `IODL 2.0` (validated discharge archive, mandatory ARPA Lombardia attribution), noting top-level `license` / `citation` remain `None` on `result.provenance`
   - `Agency documentation`: links to ARPA Lombardia, Regione Lombardia Open Data portal views, CC0 1.0 legal code, and IODL 2.0 terms.
2. **Verified live practical examples (checked live against `https://www.dati.lombardia.it`):**
   - **Opening example:** 2-day validated discharge and stage retrieval at station `871` (*Olginate S.Maria Lavello*, Adda) showing `stage_validated` (`cm` → `m`), `discharge_validated` (`m3/s`), fixed CET (`+01:00`), `result.to_polars(annotations=True)` with `stato`, exact printed output, and explanation of the informational provenance issues (`provenance.license_not_established`, `provenance.citation_not_established`) plus caveat that a successful example does not guarantee continuous coverage.
   - **Secondary snippet:** concise example showing cross-product live `647i-nhxk` retrieval (`statistic="mean"`, `it_lombardia.live_observation` annotations `stato` and `idoperatore`) and setting optional `IT_LOMBARDIA_APP_TOKEN` for keyed Socrata access.
3. **Structured body sections matching shared provider layout:**
   - `## Who measures, and who publishes` (ARPA Lombardia network scope, `80` active `storico='N'` stations including lake-level and cross-border Po-basin gauges, excluding `6` zero-data `storico='S'` entries and uncatalogued retired sensors).
   - `## What you can retrieve` with the exact canonical 6-column table header:
     ```markdown
     | Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
     ```
     covering all 4 products (`discharge_validated`, `stage_validated`, `discharge_live`, `stage_live`), seamless stitching across the `2010/2011` and `2020/2021` decade boundaries, observed `~7`-month rolling `647i-nhxk` window, and honest availability counts (`72` `available` + `8` `unknown` `stage_validated`, `32` `available` + `3` `unknown` `discharge_live`).
   - `## Station metadata` (short hydrological caveats only: `quota` lacks published unit/datum, `water_body_name` and `drainage_area_km2` are null, sensor-level `note` caveats on stage sensors `3092`, `22029`, `3062`, directing readers to `rr.metadata_fields("it_lombardia")` and `../station-metadata.md#fields-by-provider` without duplicating the generated glossary).
   - `## Observation annotations, quality codes, and sentinels` (`it_lombardia.validated_observation`, `it_lombardia.live_observation`, `stato="7"` dry-bed retention, unmeasured quality codes preserved via `rr.annotations(result, schema=...)`, and `-999` / `-9999` / `NA`/`NV`/`NC`/`ND` sentinel rules).
   - `## Time and units` (fixed CET `+01:00` year-round with no DST jump, `cm` → `m` stage conversion, unstated stage vertical datum/gauge-zero reference).
   - `## Access and request policy` (publisher `Crawl-delay: 1`, optional `IT_LOMBARDIA_APP_TOKEN` keyed tier, linking `rr.policy("it_lombardia")` and `../request-policies.md` without restating internal recommendation defaults).
   - `## Terms and citation` (clear explanation of `CC0 1.0` vs `IODL 2.0`, explaining why `result.provenance.license` / `citation` are `None`, and a clearly labeled **Suggested citation** block explicitly marked as composed by RivRetrieve rather than publisher-mandated wording).
   - `## Sources` (matching sibling guides such as `docs/providers/es_aca.md` and `docs/providers/it_piemonte.md`: catalogue snapshot date `2026-12-30`, live-example check date, and link to Program `#1305`).

### 3.2 Site Navigation, `README.md`, Coverage Map, and Generated Tables

- **`docs/README.md`:** Add `- [Italy (Lombardy): ARPA Lombardia](providers/it_lombardia.md)` alphabetically among Italian providers.
- **`mkdocs.yml`:** Add `- Italy (Lombardy, ARPA Lombardia): providers/it_lombardia.md` alphabetically under `Providers`.
- **`README.md`:**
  - Update the provider count from `forty-three` to `forty-four`.
  - Add the `it_lombardia` table row alphabetically among Italian providers (`| Italy | ARPA Lombardia (Servizio IdroNivoMeteoClima) | \`it_lombardia\` | 80 | Open (optional API key) |`).
  - Add a concise one-line pointer note linking the Lombardy provider guide (`https://rivretrieve.github.io/providers/it_lombardia/`) noting dual `CC0 1.0` / `IODL 2.0` licensing and scope.
- **Generated documentation artifacts and documentation test counts:**
  - Run `scripts/generate_reference.py` (no flags; `--check` verifies without writing) to regenerate `docs/_generated/reference-tables.md` and `docs/request-policies.md` (adding the 2 `it_lombardia.socrata` `anonymous` and `keyed` tier rows, taking the total from `53` to `55`).
  - Update the hardcoded service-policy row count from `53` to `55` in `tests/test_reference_contracts.py` (`test_request_policies_page_renders_all_services`) and `tests/test_documentation.py` (`test_service_policies_generator_surfaces_all_services_bounds_and_drift`).
  - Run `docs/scripts/metadata_fields.py --write` so `docs/station-metadata.md` turns `` `it_lombardia` `` into `` [`it_lombardia`](providers/it_lombardia.md) ``.
  - Run `docs/scripts/coverage_map.py --out docs/assets/coverage-map.png` to regenerate `docs/assets/coverage-map.png` and verify the updated 44-provider tally (noting Italy is already shaded on the country-level map via existing Italian providers, and visually inspecting the resulting PNG).

---

## 4. Verification Criteria & Scope Boundaries

Before merging the Step 7 PR into `port/it-lombardia` and closing `#1699`:
1. Both live code snippets in `docs/providers/it_lombardia.md` have been executed against `https://www.dati.lombardia.it` and their printed output blocks match verbatim (cleaning up any temporary cache/script afterward).
2. All documentation and reference contract checks pass with `PYTHONPATH=src`:
   - `docs/scripts/metadata_fields.py --check`
   - `scripts/generate_reference.py --check`
   - `pytest tests/test_documentation.py` (local Markdown links, Python snippet syntax, absolute `README.md` links, `Request policy` opening-table consistency, and `55`-row service-policy check)
   - `pytest tests/test_coverage_map.py -k "not usgs_station_inventory"` (all non-evidence coverage map & `README.md` contract checks)
   - `pytest tests/test_reference_contracts.py` (including strict `mkdocs build` with zero warnings/errors and `55`-row request-policy rendering)
3. Prose audit confirms zero em dashes (`—`), zero rhetorical contrastive negations, zero repeated RivRetrieve operating-recommendation defaults in provider prose, zero duplicated station-metadata field glossaries, and zero leaked private archive paths/receipts.
4. Zero shared-engine or provider-runtime edits; PR targets **`port/it-lombardia`** (never `main`); Program `#1305` remains open and `#870` stays at `- [ ] 🚧` until Step 8 (`#1700`).
