# Germany (Berlin) Wasserportal Berlin (`de_berlin`) — Step 7: User documentation

- **Program:** `RivRetrieve/RivRetrieve#338` (tracked in `#870`)
- **Effort issue:** `RivRetrieve/RivRetrieve#1833` — *Germany (Berlin) port: 7. User documentation*. Implementing and verifying this vision completes `#1833` and authorizes closing `#1833` on verified delivery on `port/de-berlin`.
- **Target branch:** `port/de-berlin` (**never `main`**; zero shared-engine `src/` modifications).
- **Prior steps:** Step 1 (`#1834`, closed), Step 2 (`#1830`, closed), Step 3 (`#1828`, closed), Step 4 (`#1832`, closed), Step 5 (`#1829`, closed), Step 6 (`#1831`, closed; `port/de-berlin` at `d265797f`).
- **Guides:** [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#7-user-documentation) and [`docs/AGENTS.md`](../../docs/AGENTS.md).

## Desired outcome

Provide clear, accurate, verified user-facing documentation for Germany (Berlin) Wasserportal Berlin (`de_berlin`) matching RivRetrieve's shared provider-page layout and writing guidelines, wired into repository navigation and verified by replayable documentation tests and `mkdocs build --strict`.

## Documentation deliverables

1. **Provider guide (`docs/providers/de_berlin.md`):**
   - Follow [`docs/AGENTS.md`](../../docs/AGENTS.md) (plain language for hydrologists with basic Python knowledge, no em dashes, no YAML frontmatter, no promotional language or internal-investigation narration).
   - Reuse the exact shared summary table layout (`Provider`, `Country`, `Published by`, `Read from`, `Quantities`, `Stations in the catalogue`, `Station metadata` linking `../station-metadata.md#fields-by-provider` and `rr.metadata_fields("de_berlin")` without duplicating field glossaries in body prose, `Credentials`, `Request policy` placed directly after `Credentials` stating the one-line source fact, `rr.policy("de_berlin")`, and `[Policies by provider](../request-policies.md#policies-by-provider)` without repeating RivRetrieve default pacing numbers in prose, `Licence stated by the publisher`, `Agency documentation`).
   - Provide two verified, practical Python examples using public physical filters (`quantity=...`, `frequency=...`, never internal `product_id` names) with accurate printed outputs grounded in Step 6 retained captures:
     - Daily mean discharge (`quantity="discharge"`, `frequency="P1D"`) at station `5827700` (*Sophienwerder* on the *Spree*), showing `time`, `time_zone="unknown"`, `value`, `unit="m3/s"`, and `result.issues == ()`.
     - Multi-column daily water temperature (`quantity="temperature"`, `frequency="P1D"`) at station `141` (*MS Mühlendammschleuse* on the *Spree*) illustrating `result.to_polars(annotations=True)` with `de_berlin.observation`'s `occurrence_timestamp` column (`Zeitpunkt Minimum` / `Zeitpunkt Maximum` on min/max series, null on means) and `rr.metadata(selection, extra=True)` (`Betreiber`, `Ausprägung`, `Flusskilometer`, `Messstellenstatus`).
   - Explain **Who measures, and who publishes**: Senatsverwaltung für Mobilität, Verkehr, Klimaschutz und Umwelt (SenMVKU) operating Wasserportal Berlin across 118 hosted UTM 33N surface-water gauges (`65` Land Berlin `ows`, `12` Land Berlin `owq`, `40` WSV `wws`/`wdf`, `1` Land Mecklenburg-Vorpommern `5811000` *Bolt OP*), explicit exclusions (`14` Brandenburg `GK4` external links, `56` `opq`, `39` `bgqs`), and overlap with `de_pegelonline` and `de_niwis`.
   - Use the exact canonical **What you can retrieve** table header (`| Quantity filter | Source field / \`variant\` | Frequency | Statistic | Source unit | Returned unit |`) listing all **15** supported products (`3` stage, `5` discharge, `7` water temperature) and noting why monthly stage min/max are excluded (whole-meter rounding in upstream CSV).
   - Document **Annotations (`de_berlin.observation`)**, **Units, vertical datum, and missing values** (`m+NHN` above sea level `NHN`, `Pegelnullpunkt` in `elevation_m`, `-777` and `round(PNP - 7.77, 2)` sentinel masking, preserved negative reverse-canal discharge), **Time, coverage, and API behavior** (`time_zone="unknown"` / `rr.to_utc` raises `FatalContractError`, summer-DST duplicate collapsing on Land Berlin `tw`/`mw`, fixed-CET 15-min `ew` rolling ~5-year window and automatic `sdatum` omission on long spans to avoid the 1,825-day cap, WSV daily-only `wdf` `ew` returning `OutcomeStatus.UNSUPPORTED`, and `rr.policy("de_berlin")`).
   - Explain **Terms and citation** in plain English (`dl-de/by-2-0`, *Datenlizenz Deutschland – Namensnennung – Version 2.0*, using en dashes rather than em dashes, with mandatory CKAN attribution wording `"Wasserportal Berlin / [Titel des Datensatzes/ Nummer der Messstelle]"` and suggested citation).
   - Include a **Sources** section citing official Wasserportal Berlin, Berlin Open Data CKAN, and GovData `dl-de/by-2-0` URLs checked on `2026-12-31`.

2. **Navigation, generated tables, metadata tables, and cross-references:**
   - Register `de_berlin` in `docs/README.md`, `mkdocs.yml`, `README.md` (updating `"forty-nine"` to `"fifty"` providers and adding the `de_berlin` row with `118` stations, `Open`, agency linked to `https://rivretrieve.github.io/providers/de_berlin/`, and bare `` `de_berlin` `` in `Provider`), and `docs/providers/de_niwis.md` (cross-reference alongside other German state providers).
   - Run `python scripts/generate_reference.py` to regenerate `docs/_generated/reference-tables.md` and `docs/request-policies.md` with `de_berlin`.
   - Run `python docs/scripts/metadata_fields.py --write` to upgrade `de_berlin` in `docs/station-metadata.md` to `` [`de_berlin`](providers/de_berlin.md) ``, and add a `de_berlin` (`dl-de/by-2-0`) bullet under `## Data rights` in `docs/station-metadata.md`.
   - Do **not** edit `docs/providers/index.md` unless a repository contract explicitly requires it.

3. **Replayable documentation tests (`tests/test_de_berlin_documentation.py`) and shared doc contract updates:**
   - Add `tests/test_de_berlin_documentation.py` executing the code snippets from `docs/providers/de_berlin.md` against stubbed `HttpClient` payloads matching Step 6 retained responses and asserting exact printed output parity.
   - Update `tests/test_documentation.py` and `tests/test_reference_contracts.py` service-policy row count assertions from `60` to `61` for `de_berlin.wasserportal_berlin` (and any other docs/SEO/coverage-map registries as required).

## Verification criteria

- `pytest -q --logic-only tests/test_de_berlin_documentation.py tests/test_documentation.py tests/test_reference_contracts.py tests/test_docs_seo.py tests/test_coverage_map.py tests/test_provider_service_policies.py` all pass.
- `python scripts/generate_reference.py --check`, `python docs/scripts/metadata_fields.py --check`, `mkdocs build --strict`, `ruff check src tests`, and `ruff format --check src tests` all pass.
- Zero shared-engine `src/` files modified on `port/de-berlin`.
