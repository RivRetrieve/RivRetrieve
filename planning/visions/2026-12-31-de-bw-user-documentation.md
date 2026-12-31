# Germany (Baden-Württemberg) LUBW (`de_bw`), Step 7: User documentation

- **Associated issue:** [RivRetrieve/RivRetrieve#1691](https://github.com/RivRetrieve/RivRetrieve/issues/1691) (*Germany (Baden-Württemberg) port: 7. User documentation*). Delivering and verifying the documentation and documentation tests below on `port/de-bw` completes `#1691`.
- **Program context:** Part of [RivRetrieve/RivRetrieve#884](https://github.com/RivRetrieve/RivRetrieve/issues/884) (tracked in [RivRetrieve/RivRetrieve#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)). `#884` stays open and `#870` stays `- [ ] 🚧` after Step 7 completes.
- **Target branch:** `RivRetrieve/RivRetrieve` **`port/de-bw`** (never `main`; base commit `0febff3095cf4a3c86db2622fbad7fc127c2378c` after Step 6 PR `#1764`). Self-contained in `RivRetrieve/RivRetrieve` with no `RivRetrieve/verification-evidence` PR required.
- **Prior completed visions (on `port/de-bw`):**
  - Step 1 (`#1685`): [`planning/visions/2026-12-30-de-bw-source-scope-and-access.md`](2026-12-30-de-bw-source-scope-and-access.md)
  - Step 2 (`#1686`): [`planning/visions/2026-12-30-de-bw-station-catalogue-and-metadata.md`](2026-12-30-de-bw-station-catalogue-and-metadata.md)
  - Step 3 (`#1687`): [`planning/visions/2026-12-30-de-bw-series-identity-and-physical-meaning.md`](2026-12-30-de-bw-series-identity-and-physical-meaning.md)
  - Step 4 (`#1688`): [`planning/visions/2026-12-30-de-bw-retrieval-behavior.md`](2026-12-30-de-bw-retrieval-behavior.md)
  - Step 5 (`#1689`): [`planning/visions/2026-12-30-de-bw-provider-integration.md`](2026-12-30-de-bw-provider-integration.md)
  - Step 6 (`#1690`): [`planning/visions/2026-12-31-de-bw-verification.md`](2026-12-31-de-bw-verification.md)

## Objective

Complete **Step 7: User documentation** per [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#7-user-documentation) and [`docs/AGENTS.md`](../../docs/AGENTS.md) so hydrology users can understand what `de_bw` retrieves from LUBW UDO 4.0, run a verified practical example, respect LUBW's `UIS-Nutzungsvereinbarung` terms and attribution, and recognize all material caveats (time zone, stage vertical datum, sentinel/negative values, raw recent data, `Messstellennummer` vs HVZ/NIZ `DASA` identifiers, and deferred v1 routes) without reconstructing maintainer records.

Completing Step 7 also resolves the remaining Step 7 documentation and strict MkDocs contract checks on `port/de-bw`: `tests/test_documentation.py` (including local links, provider request-policy consistency, and the `54`-service count) and all `28` `mkdocs build --strict` tests in `tests/test_reference_contracts.py`.

## Repository facts established before Step 7

- **Packaged `de_bw` catalogue on `port/de-bw` (`0febff30`):**
  - `255` admitted state river gauges (`1,020` selectable series across `4` products: `daily_discharge`, `daily_stage`, `15min_discharge`, `15min_stage`).
  - `253` gauges have `EPSG:4326` coordinates from LUBW UDO 4.0 KML; `2` gauges lack valid KML coordinates because UDO KML emits `(0.0, 90.0)` North Pole placeholders (`1118` *Königsbronn / Leerausbach* and `1462` *Wendlingen-Kläranlage / Neckar*), which RivRetrieve nulls out with `crs="unknown"`.
  - `8` gauges carry verbatim `(Add.)` station-name suffixes (for example `76167` *Bleibach-WKA (Add.)*).
  - `3` Bodensee lake-level gauges (`906`, `913`, `76171`) are intentionally excluded from the river catalogue.
  - Station metadata exposes core `station_name` (`Station`) and `water_body_name` (`Gewässer`), with no extra columns (`in_extra=False`), no drainage area, and no elevation or vertical datum in UDO 4.0.
  - `provider.json` records `license = null` and verbatim German attribution text:
    `Bei der Weiterverwendung der Daten ist an geeigneter Stelle wie folgt auf die LUBW hinzuweisen: „Grundlage: Daten aus dem Umweltinformationssystem (UIS) der LUBW Landesanstalt für Umwelt Baden-Württemberg".`
  - Because `license` is `null`, `rr.fetch(...)` emits the informational issue `('info', 'provenance.license_not_established')`.
- **Current Step 7 test failures on `port/de-bw` (`0febff30`):**
  - `tests/test_documentation.py::test_documentation_local_links_and_python_syntax` (broken `providers/de_bw.md` link in `docs/request-policies.md`).
  - `tests/test_documentation.py::test_provider_pages_document_request_policy_consistently` (missing `docs/providers/de_bw.md`).
  - `tests/test_documentation.py::test_service_policies_generator_surfaces_all_services_bounds_and_drift` (hardcoded `53` services in `tests/test_documentation.py` needs update to `54` for `de_bw.udo`).
  - `tests/test_reference_contracts.py` (`28` fixture errors caused by `mkdocs build --strict` failing on the missing `providers/de_bw.md` link, plus `test_request_policies_page_renders_all_services` at line 238 hardcoding `assert len(rows) == 53`, which must be updated to `54`).
  - `docs/station-metadata.md` line 147 renders plain `` `de_bw` `` until `docs/providers/de_bw.md` exists and `docs/scripts/metadata_fields.py` is re-run.
- **Verified retained capture available for Step 7 example replay:**
  - `maintenance/observations/de_bw/retrieval/verification_web/de-bw-ver-daily-105-q.{body,receipt.json}` (from `de_bw-verification-2026-12-31-v1`, merged in `RivRetrieve/verification-evidence#336` at `408702c`) contains full daily discharge for `105` (*Kirchen-Hausen / Donau*) from `1922-11-01` through `2026-12-31`.

## Settled Step 7 Requirements

### 1. Provider guide (`docs/providers/de_bw.md`)

Author `docs/providers/de_bw.md` strictly following [`docs/AGENTS.md`](../../docs/AGENTS.md) (plain, factual hydrology prose; zero em dashes; zero spaced double hyphens; no rhetorical contrastive negation; no internal column or attribute names such as `product_id` or `result.outcomes`) and reusing the shared provider-page structure verbatim (matching [`docs/providers/de_rlp.md`](../../docs/providers/de_rlp.md) and [`docs/providers/de_bayern.md`](../../docs/providers/de_bayern.md)):

- **Opening header & summary table:**
  - Title, `[Documentation index](../README.md) · [Usage](../usage.md)` breadcrumb, and summary table containing `Provider` (`de_bw`), `Country` (`Germany` or `Germany (Baden-Württemberg)`), `Published by` (LUBW Landesanstalt für Umwelt Baden-Württemberg), `Read from` (UDO 4.0 `EXPORTVIEWS` at `umweltdaten.lubw.baden-wuerttemberg.de/w/`), `Quantities` (`Discharge, stage`), `Stations in the catalogue` (`255` state river gauges, availability depends on station and quantity), `Station metadata` (concise summary linking `../station-metadata.md#fields-by-provider` and `rr.metadata_fields("de_bw")` without duplicating field glossaries), `Credentials` (`None`), `Request policy` (directly after `Credentials`, one-line source fact stating no published numeric rate limit, `rr.policy("de_bw")`, and link to `[Policies by provider](../request-policies.md#policies-by-provider)` without repeating RivRetrieve pacing defaults), `Terms stated by publisher` (`UIS-Nutzungsvereinbarung`, free reuse with mandatory attribution), and `Agency documentation` links.
- **Opening worked Python example & verified output:**
  - Retrieve 5 days of daily mean discharge at station `105`, Kirchen-Hausen on the Donau (`start="2026-12-23"`, `end="2026-12-27"`, `cache="bypass"`), printing `time`, `time_zone`, `value`, `unit` via `.write_csv()`, `result.data.height`, and `[(issue.severity, issue.code) for issue in result.issues]`, followed by an exact verified `Output:` block.
  - Briefly explain `time_zone="unknown"`, why `provenance.license_not_established` is informational (no short licence identifier in `provider.json`, not a failed retrieval), and that live operational records can reflect retrospective revisions.
- **Section: `Who measures, and who publishes`:**
  - Explain LUBW's *Landespegel* river network (`255` stations in the catalogue; `253` with `EPSG:4326` coordinates and `2` lacking valid KML coordinates because UDO KML publishes `(0.0, 90.0)` placeholders: `1118` and `1462`; `8` stations carrying verbatim `(Add.)` suffixes).
  - Clearly warn users that `station_id` uses LUBW UDO's numeric **`Messstellennummer`** (for example `"105"`), which is distinct from the **`DASA`** identifiers used on LUBW's HVZ and NIZ portals.
  - Include a brief cross-provider note distinguishing `de_bw` (Baden-Württemberg state gauges) from federal waterway gauges in [`de_pegelonline`](de_pegelonline.md) and nationwide LAWA/BfG records in [`de_niwis`](de_niwis.md).
  - List explicit v1 exclusions cleanly: the `3` Bodensee lake-level gauges (`906`, `913`, `76171`), historical sub-daily archives behind UDO's interactive Cadenza workbooks, and Baden-Württemberg's river water-temperature network.
- **Section: `What you can retrieve`:**
  - Use the exact shared 6-column table header:
    `| Quantity filter | Source field / \`variant\` | Frequency | Statistic | Source unit | Returned unit |`
    covering all `4` products (`landespegel-bw-tagesmittelwert:parameter-id=1` daily mean discharge `m³/s` -> `m3/s`, `parameter-id=2` daily mean stage `cm` -> `m`, `landespegel-bw-tagesaktuelle-werte:parameter-id=1` 15-min mean discharge `m³/s` -> `m3/s`, `parameter-id=2` 15-min mean stage `cm` -> `m`).
  - Explain unit conversions (`cm` to `m`, divide by 100), no separate `variant` or observation-level quality-code column, `SOURCE_SILENT` stage `vertical_reference` and `vertical_datum`, `"-999"` source missing sentinels preserved as `None` on their timestamps distinctly from absent timestamps, verbatim preservation of negative stages and discharges without silent filtering, and UDO 4.0's 3-significant-figure display precision and raw/unverified recent-data caveats.
  - Include a short offline inspection snippet calling `rr.series(...)` and `rr.metadata(...)` on `105` (and directing readers to `rr.metadata_fields("de_bw")`).
- **Section: `Time, coverage, and API behavior`:**
  - Explain `time_zone="unknown"` and why `rr.to_utc(result)` raises `FatalContractError`.
  - Explain daily multi-decade depth (back to `1922` at `105`) with intraday mutation of today's partial daily mean, rolling 5-day 15-minute retention with ~2 to 4 hour ingestion lag, and why empty `HTTP 200` responses on unmeasured series are reported as unresolved (never cached as permanently empty).
  - Point to `rr.policy("de_bw")` and `../request-policies.md` without duplicating RivRetrieve's default pacing numbers in body prose.
- **Section: `Terms and citation`:**
  - Quote LUBW's mandatory German `UIS-Nutzungsvereinbarung` attribution clause verbatim.
  - Provide a concise plain-English summary of UIS terms (free reuse with mandatory attribution, no warranty, raw operational data disclaimer) and note that `rr.describe("de_bw")` records LUBW's verbatim citation while leaving `license` unset because UIS specifies custom terms rather than a short SPDX identifier.
  - Provide a clearly labeled **Suggested citation composed by RivRetrieve** noting RivRetrieve's stage conversion from `cm` to `m`.
- **Section: `Sources`:**
  - List official LUBW URLs checked (`umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel`, `www.lubw.baden-wuerttemberg.de/umweltinformationssystem/nutzungsvereinbarung`, `rips-metadaten.lubw.de`, `www.lubw.baden-wuerttemberg.de/wasser/pegel-und-datendienst`) plus links to the private verification archive and Program `#884`.

### 2. Navigation, generated station-metadata link, and documentation tests

- **Navigation:**
  - Add `- [Germany (Baden-Württemberg): LUBW (UDO 4.0)](providers/de_bw.md)` alphabetically before Bavaria in `docs/README.md`.
  - Add `- Germany (Baden-Württemberg, LUBW UDO 4.0): providers/de_bw.md` alphabetically before Bavaria in `mkdocs.yml`.
- **Generated station-metadata page:**
  - Re-run `python docs/scripts/metadata_fields.py --write` so `docs/station-metadata.md` upgrades `` `de_bw` `` to `` [`de_bw`](providers/de_bw.md) `` (and verify `docs/scripts/metadata_fields.py --check` passes), and add a `de_bw` UIS-terms bullet under `## Data rights` in `docs/station-metadata.md` (linking `providers/de_bw.md#terms-and-citation`, matching `de_bayern` and `de_rlp`).
- **Shared service-count tests:**
  - Update `assert len(data_rows) == 53` to `54` in `tests/test_documentation.py::test_service_policies_generator_surfaces_all_services_bounds_and_drift` and `assert len(rows) == 53` to `54` in `tests/test_reference_contracts.py::test_request_policies_page_renders_all_services`.
- **Provider documentation test (`tests/test_de_bw_documentation.py`):**
  - Mirror `tests/test_de_rlp_documentation.py`:
    - Check zero em dashes (`\u2014`) and zero spaced double hyphens in both `docs/providers/de_bw.md` and `planning/visions/2026-12-31-de-bw-user-documentation.md`.
    - Check no `"Port in progress"`, `"product_id"`, or `"result.outcomes"` in `docs/providers/de_bw.md`.
    - Verify `Request policy` row (`rr.policy("de_bw")`, `../request-policies.md#policies-by-provider`), `Station metadata` link, `docs/README.md`, `mkdocs.yml`, and `docs/station-metadata.md` entries (including the `## Data rights` link).
    - Verify packaged catalogue invariants (`255` stations, `1,020` series, `2` stations without coordinates, `3` excluded Bodensee IDs raising `UnknownStationError`, `provider.json` `license is None` and verbatim `citation` matching `rr.describe("de_bw")`).
    - Parse the 6-column `What you can retrieve` table and assert all `4` rows match `SERIES_SPECS` and packaged series facts (`quantity`, `native_id`, `frequency`, `statistic`, `source_unit`, `unit`).
    - Decorate an execution test with `@pytest.mark.recorded("maintenance/observations/de_bw/retrieval")` that replays Python block 0 against the genuine retained `verification_web/de-bw-ver-daily-105-q` capture (matching URL and query parameters via `urlsplit` / `parse_qs` as in `tests/test_de_bw_recorded_public.py`) and asserts exact stdout parity with the documented `Output:` block, and executes Python block 1 offline with a network-forbidding transport.

## Scope Boundaries & Explicit Exclusions

- **Zero `src/` or catalogue edits:** `git diff --name-only origin/port/de-bw src/` must be empty.
- **No `RivRetrieve/verification-evidence` PR:** Step 7 reuses `de_bw-verification-2026-12-31-v1` (already merged on `verification-evidence` `main` at `408702c`).
- **Privacy boundary:** No private archive internals, receipts, benchmark tables, or local filesystem paths in public docs or tests.
- **Deferred to Step 8 (`#1692`):** Final review and manual merge stop gate into `main` (and updating `#870` from `- [ ] 🚧` to `- [x]`).

## Deliverables & Completion Criteria

Step 7 (`#1691`) is complete when:
1. **Public documentation PR (`RivRetrieve/RivRetrieve` targeting `port/de-bw`, independently reviewed & merged):**
   - Creates `docs/providers/de_bw.md` and `tests/test_de_bw_documentation.py`.
   - Updates `docs/README.md`, `mkdocs.yml`, `docs/station-metadata.md` (via `python docs/scripts/metadata_fields.py --write` plus the `## Data rights` bullet), `tests/test_documentation.py` (`53` -> `54`), and `tests/test_reference_contracts.py` (`53` -> `54`).
   - Passes on merged `port/de-bw`:
     - `pytest -q --logic-only tests/test_documentation.py tests/test_reference_contracts.py tests/test_de_bw_documentation.py tests/test_de_bw_public.py tests/test_de_bw_catalogue.py tests/test_de_bw_series.py tests/test_de_bw_retrieval.py tests/test_coverage_map.py tests/test_provider_service_policies.py`
     - `python scripts/generate_reference.py --check` and `python docs/scripts/metadata_fields.py --check`
     - `ruff check` and `ruff format --check`
     - Controlled `verify.py --catalogue-inputs` against merged `port/de-bw` and `RivRetrieve/verification-evidence` `main` (`408702c` or newer) covering `tests/test_de_bw_documentation.py`, `tests/test_de_bw_recorded_public.py`, `tests/test_catalogue_origin_certification.py`, and `tests/test_station_metadata_areas.py` (`-k de_bw`), immediately cleaning heavy ephemeral subdirectories afterward.
2. **Public handoff:** Post a concise, safe public Step 7 summary on [RivRetrieve/RivRetrieve#1691](https://github.com/RivRetrieve/RivRetrieve/issues/1691), close `#1691` (`COMPLETED`), and confirm `#884` remains open and `#870` stays `- [ ] 🚧`. Stop before Step 8 (`#1692`, manual-review stop gate).
