# Germany (Schleswig-Holstein, LfU SH) port: 7. User documentation

- **Associated Effort issue:** [RivRetrieve/RivRetrieve#1772](https://github.com/RivRetrieve/RivRetrieve/issues/1772) (Program [RivRetrieve/RivRetrieve#1301](https://github.com/RivRetrieve/RivRetrieve/issues/1301), tracked in [RivRetrieve/RivRetrieve#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Completion scope:** Implementing and verifying this vision completes Effort `#1772` (Step 7: User documentation) on `port/de-sh`. It does not close Program `#1301`, tracking issue `#870`, or Step 8 (`#1780`, the manual-review stop gate).
- **Target branch:** `port/de-sh` (never `main`)

## Desired outcome and why it matters

Publish accurate, plain-language user documentation and documentation contract tests for the Schleswig-Holstein (`de_sh`, Landesamt für Umwelt des Landes Schleswig-Holstein / LfU SH) provider on `port/de-sh`, with zero changes to `src/` or the packaged `catalogue/` artifacts.

Right now on `port/de-sh` (HEAD `0f2b23e9`), `de_sh` is integrated, packaged, and verified through Step 6 (`#1773`), and generated pages (`docs/request-policies.md`, `docs/_generated/reference-tables.md`, and `docs/station-metadata.md`) already surface `de_sh`. However, `docs/providers/de_sh.md` does not yet exist, `docs/README.md`, `mkdocs.yml`, and `README.md` do not list `de_sh`, `docs/station-metadata.md` leaves `de_sh` unlinked, and the documentation and coverage-count test suites fail (`test_documentation.py`, strict MkDocs build in `test_reference_contracts.py`, and `test_coverage_map.py`).

Completing Step 7 gives hydrology users a clear, standalone guide to discovering, retrieving, interpreting, and citing `de_sh` discharge and stage observations, and brings the full documentation, reference-contract, and coverage-count test suite to green on `port/de-sh` ahead of Step 8 manual review (`#1780`).

## Scope boundaries and explicit exclusions

- **In scope (public repository `RivRetrieve`, targeting `port/de-sh`):**
  1. New provider user guide at `docs/providers/de_sh.md`.
  2. Navigation and index updates in `docs/README.md` and `mkdocs.yml`.
  3. Metadata page update in `docs/station-metadata.md` (regenerated via `docs/scripts/metadata_fields.py` so `de_sh` links to `providers/de_sh.md`, plus a `de_sh` licensing summary bullet in the provider terms list near the bottom of the page).
  4. Top-level `README.md` update (`forty-six` to `forty-seven` providers in thirty-four countries, alphabetical `de_sh` table row with `514` stations and `Open` access, and a concise Germany note clarifying `de_sh`'s 7-gauge overlap with `de_niwis` and non-overlapping federal waterways in `de_pegelonline`).
  5. New documentation contract and replayable example test module `tests/test_de_sh_documentation.py`.
  6. Hardcoded service-policy table row count updates (`56` to `58`) in `tests/test_documentation.py` and `tests/test_reference_contracts.py` (accounting for the two registered `de_sh` services: `de_sh.hsi` and `de_sh.opendata`).
- **Explicit exclusions:**
  - Zero edits to `src/` or `src/rivretrieve/_internal/providers/de_sh/catalogue/`.
  - No regeneration of `docs/assets/coverage-map.png` (Germany is already shaded as an implemented country).
  - No new live network captures, no private archive publications, and no changes to `RivRetrieve/verification-evidence` (all documented fetch examples replay from existing retained captures under `maintenance/observations/de_sh/retrieval`).
  - No edits to `#870` (remains `- [ ] 🚧` until Step 8 merge to `main`) and no edits to earlier closed issues or comments (including leaving the minor `#1771` typo in the `#1773` closing comment untouched).
  - No merge to `main`; Step 8 (`#1780`) remains the manual-review stop gate.

## Settled decisions and documentation contract

### 1. Style and authoring rules (`docs/AGENTS.md` and `docs/maintenance/provider-ports.md#7-user-documentation`)

- Write in a factual, plain-language explanatory voice aimed at hydrology users.
- **No em dashes (`\u2014`)** and **no spaced double hyphens** in `docs/providers/de_sh.md` or this Step 7 vision file (enforced by automated tests).
- Avoid rhetorical contrastive negation ("not X, but Y" phrasing where a direct factual statement is clearer).
- Never expose internal implementation identifiers such as `product_id` or `result.outcomes` in user-facing prose or examples.
- Follow the exact required header-table structure:
  - Include `Provider`, `Country`, `Published by`, `Read from`, `Quantities`, `Stations in the catalogue`, `Station metadata`, `Credentials`, `Request policy` (directly after `Credentials`), `Licence stated by publisher`, and `Agency documentation`.
  - In `Station metadata`, summarize the core and extra fields, mention `rr.metadata_fields("de_sh")`, and link `../station-metadata.md#fields-by-provider`. Do not hand-duplicate the `StationMetadataField` glossary already rendered in `docs/station-metadata.md` and `rr.metadata_fields("de_sh")`.
  - In `Request policy`, document both hosts (`de_sh.hsi` for runtime observations where `/robots.txt` returns HTTP 404 and no numeric rate limit is published; `de_sh.opendata` for catalogue capture where `robots.txt` declares `Crawl-delay: 10`), mention `rr.policy("de_sh")`, and link `../request-policies.md#policies-by-provider`. Do not repeat RivRetrieve's operating-recommendation defaults (`1 s`, `max_in_flight=1`, `10.5 s`) in body prose; direct readers to `rr.policy("de_sh")` and `docs/request-policies.md`.

### 2. Three executable Python examples in `docs/providers/de_sh.md`

Include three compact, focused Python examples, all verified offline or replayed against retained evidence in `tests/test_de_sh_documentation.py`:

1. **Opening discharge fetch (with exact `Output:` block):** Use station `114069` (*Treia* on the *Treene*, active `in Betrieb`, drainage area `480.72 km²`) to fetch a short 5-day `discharge` window from the retained capture `de-sh-114069-q-csv`, showing values in `m3/s`, `time_zone="unknown"`, row count, and the two expected informational provenance issues (`('info', 'provenance.license_not_established')` and `('info', 'provenance.citation_not_established')`). Explain clearly in prose directly below the output that those informational issues reflect the dual open-licence catalogue where scalar `license` and `citation` are intentionally left unset rather than a retrieval failure, and note the check date against the retained response.
2. **Offline discovery and metadata inspection (zero network):** Show `rr.series(...)`, `rr.metadata(..., extra=True)` (highlighting `station_name`, `water_body_name`, `drainage_area_km2`, verbatim `pnp`, and `betriebsstatus`), `rr.metadata_fields("de_sh")`, and `rr.policy("de_sh")`.
3. **Stage variants, slot-level QA annotations, and UTC conversion (replayed from a retained stage capture):** Use a retained mixed-variant stage capture from `maintenance/observations/de_sh/retrieval` (recommended: `114488` *Poggensee* from `series_web/de-sh-114488-w-csv`, which carries both `ew` and `mw` variants plus `1,548` unmeasured `"null"` slots) to demonstrate:
   - stage conversion from `cm` to `m` (divided by 100);
   - response-discovered `variant` inspection via `rr.series(result)` and filtering via `rr.pick(result, variant=...)`;
   - quality-assurance status annotations (`wasserstand_status`: `0` / `1`), distinguishing `result.to_polars(annotations=True)` (which projects `wasserstand_status` onto measured rows only) from `rr.annotations(result)` (annotation summary including `unmeasured_count`) and `rr.annotations(result, schema="de_sh.wasserstand_observations")` (which returns all slot-level records including unmeasured `"null"` slots);
   - time-zone behavior: `rr.to_utc(result)` succeeds on `stage` (fixed `MEZ`, `+01:00`) whereas calling `rr.to_utc(...)` on `discharge` (`time_zone="unknown"`) raises `FatalContractError`.

Exact 5-day date slices and the specific retained stage station chosen from existing retained captures in `maintenance/observations/de_sh/retrieval` are left to the implementing agent so the printed outputs stay concise and clear.

### 3. `What you can retrieve` table (6 concrete `(quantity, variant)` rows)

Use the exact six-column header:

```markdown
| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
```

Include these six `(quantity, variant)` rows covering standard discharge (`mw`, `ew`) and all four stage variants (`mw`, `ew`, `thw`, `tlw`):

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `abfluss` / `mw` | `P1D` | Mean | `m3/s` | `m3/s` |
| `discharge` | `abfluss` / `ew` | Unknown | Unknown | `m3/s` | `m3/s` |
| `stage` | `wasserstand` / `mw` | `P1D` | Mean | `cm` | `m` |
| `stage` | `wasserstand` / `ew` | Unknown | Unknown | `cm` | `m` |
| `stage` | `wasserstand` / `thw` | Unknown | Maximum | `cm` | `m` |
| `stage` | `wasserstand` / `tlw` | Unknown | Minimum | `cm` | `m` |

Directly beneath the table, explain clearly that `valueType` variants (`mw` daily mean, `ew` single reading, `thw` tidal high water, `tlw` tidal low water) are response-discovered (`1:N`) at fetch time: offline `rr.series(selection)` shows product-level placeholders (`published_id=None`), while concrete variants appear in `rr.series(result)` after `rr.fetch(...)` and can be filtered with `rr.pick(result, variant=...)`. Also note concisely that while LfU SH's Frictionless schema and RivRetrieve's parser admit all four `valueType` codes for both CSV families, retained discharge captures contained `mw` daily means and tidal `thw`/`tlw` values occur on tidal stage gauges.

### 4. Network scope, physical semantics, and source caveats to document

Document these verified `de_sh` facts accurately (referencing Steps 1 to 6 visions on `port/de-sh`):

- **Who measures and publishes:** Landesamt für Umwelt des Landes Schleswig-Holstein (LfU SH) publishes gauge datasets on the Schleswig-Holstein Open Data portal (`opendata.schleswig-holstein.de`, CKAN organization `lfu`, tag `Pegel`) pointing to static observation CSVs at `https://hsi-sh.de/pegel/download/{mstnr}_{q|w}_messwerte.csv` and official Frictionless schemas (`pegel-abfluss.json`, `pegel-wasserstand.json`). No credentials or API key are required.
- **Catalogue counts and marine filter:** The packaged catalogue contains `514` gauges (`221` discharge and `514` stage; `735` station-product pairs) after metadata-only exclusion of `106` explicitly marine-tagged stations (`103` tagged `Nordsee`, including `111091` via the LLUR supplement, plus `3` tagged `Salzwasserbiotop Beltringharde`). The catalogue retains inland rivers, canals, `Binnenpegel`, estuarine river gauges, inland lakes, and coastal lagoons without a `Nordsee` tag.
- **Identifiers, coordinates, and Null-Island sentinel:** Station identifiers are 6-digit numeric gauge codes (`mstnr`, such as `"114069"`). LfU SH CKAN `extras.spatial` natively publishes WGS84 (`EPSG:4326`) coordinates, so RivRetrieve performs no coordinate reprojection. Station `114511` (*Bottschlotter See*) carries a Null-Island `(0.0, 0.0)` coordinate sentinel in the source and therefore has null `latitude` and `longitude` (with `crs="EPSG:4326"`) in the packaged catalogue.
- **Stage vertical reference vs. `pnp` metadata:** Stage observations leave `vertical_reference` and `vertical_datum` unset (`None`, `source_silent`) because LfU SH mixes centimetres above gauge zero (`PNP`) and centimetres above sea level across stations without a uniform machine-readable datum flag. Separately, in `rr.metadata(...)`, core `elevation_m` and `elevation_datum` are left null because the predecessor LLUR `pegel-stammdaten` metadata table publishes neither a unit nor a vertical datum (`NHN` vs. `NN`) for `pnp` and contains `0.0` values on 136 stations; RivRetrieve preserves `pnp` and `pnp_gueltig_ab` verbatim as extra metadata fields (`rr.metadata(..., extra=True)`).
- **Time zones:** `wasserstand` (stage) timestamps are fixed `MEZ` (`+01:00`, no daylight-saving shift) and support `rr.to_utc(result)`. `abfluss` (discharge) timestamps do not have a publisher-declared time zone, so `time_zone` is `"unknown"` and `rr.to_utc(result)` raises `FatalContractError`.
- **QA status annotations, revisability, and unmeasured slots:** Both CSV families include a status column (`abfluss_status` or `wasserstand_status` with values `0` for *nicht qualitätsgesichert* / unverified and `1` for *qualitätsgesichert* / verified) alongside explicit `"null"` value slots, and static CSVs are re-exported daily with revisable `status=0` rows. RivRetrieve omits `"null"` slots from `result.data` while preserving all measured and unmeasured slots with their status flags in `de_sh.abfluss_observations` and `de_sh.wasserstand_observations`: `result.to_polars(annotations=True)` joins status flags onto measured rows, `rr.annotations(result)` summarizes available annotation fields and `unmeasured_count`, and `rr.annotations(result, schema=...)` returns every slot including unmeasured `"null"` slots.
- **Active `abfluss` validation lag, unresolved tails, and HTTP 404 behavior:** Discharge series depend on validated stage-discharge rating curves and frequently lag 1 to 9 years behind stage or end cleanly at the last validated date. When a requested window extends past a lagging `abfluss` or retired (`stillgelegt`) station's last published row, RivRetrieve marks the uncovered tail as `UNRESOLVED` in `rr.series(result)` instead of caching it as permanently empty. Missing CSV files return HTTP 404, which RivRetrieve reports as a failed retrieval rather than caching as empty.
- **Overlaps and legal exclusions:** `de_sh` overlaps [`de_niwis`](de_niwis.md) on `7` curated `DESH` gauges (`114064`, `114068`, `114069`, `114075`, `114105`, `114314`, `114333`) and has zero station overlap with [`de_pegelonline`](de_pegelonline.md), which covers federal waterways operated by WSV. Explicitly note that unlisted `hsi-sh.de` portal routes (`hsidata/`, `hsidatajahr/`, `stamm_csv/`) are governed by the restrictive `hsi-sh.de/impressum.html` terms (non-commercial, no modification) and are excluded from `de_sh`.

### 5. Terms and dual-licence suggested citation

- Document both open licences clearly with official links:
  - **CC BY 4.0** (`LfU-SH`): LfU SH CKAN `Pegel` datasets (including `station_name`, `water_body_name`, `betriebsstatus`, `contact_name`, and `EPSG:4326` coordinates), Frictionless schemas, and `hsi-sh.de/pegel/download/` observation CSVs across all `514` stations.
  - **Datenlizenz Deutschland Namensnennung 2.0 (`dl-by-de/2.0`, `LLUR-SH`):** Frozen `2020-01-22` predecessor LLUR `pegel-stammdaten` metadata supplement contributing five supplementary station attributes (`einzugsgebiet`, `gewaesserfolge`, `stillgelegtAm`, `pnp`, `pnp_gueltig_ab`) to `465/514` stations.
- Explain clearly why `provider.json` and `rr.describe("de_sh")` leave scalar `license` and `citation` as `None` (two open licences apply across the catalogue, and neither specifies a single fixed citation string), causing `rr.fetch(...)` to emit the two informational provenance issues.
- Provide a **suggested citation composed by RivRetrieve** (explicitly labelled as a suggested citation, not a publisher-mandated string) that credits both `LfU-SH` (`CC BY 4.0`) and `LLUR-SH` (`dl-by-de/2.0`), includes access-date and URL placeholders, and discloses RivRetrieve's actual transformations (stage converted from `cm` to `m`, without claiming any coordinate reprojection).

### 6. Repository-wide navigation, metadata, `README.md`, and tests

- **`docs/README.md`:** Add alphabetical bullet under Germany: `- [Germany (Schleswig-Holstein): LfU SH Pegel](providers/de_sh.md)` (or closely matching title used in `docs/providers/de_sh.md`).
- **`mkdocs.yml`:** Add alphabetical nav entry under `Providers`: `- Germany (Schleswig-Holstein, LfU SH): providers/de_sh.md`.
- **`docs/station-metadata.md`:** Regenerate via `docs/scripts/metadata_fields.py` so `| `de_sh` |` becomes `| [`de_sh`](providers/de_sh.md) |`, and add a concise `de_sh` licensing summary bullet in the provider terms list near the bottom of `docs/station-metadata.md` linking `providers/de_sh.md#terms-and-citation`.
- **`README.md`:** Update `forty-six different providers` to `forty-seven different providers`, insert the alphabetical Germany row for `de_sh` (`Landesamt für Umwelt des Landes Schleswig-Holstein (LfU SH)` | `` `de_sh` `` | `514` | `Open`), and add a concise Germany note clarifying `de_sh`'s 7-gauge overlap with `de_niwis` and non-overlapping federal waterways in `de_pegelonline`.
- **`tests/test_documentation.py` and `tests/test_reference_contracts.py`:** Update hardcoded service-policy table row assertions from `56` to `58`.
- **`tests/test_de_sh_documentation.py`:** Follow the structure of existing German documentation tests on `port/de-sh` (`tests/test_de_rlp_documentation.py` and `tests/test_de_bayern_documentation.py`):
  - Assert zero em dashes (`\u2014`) and zero spaced double hyphens in both `docs/providers/de_sh.md` and `planning/visions/2026-12-31-de-sh-user-documentation.md`.
  - Assert no `"Port in progress"`, no `product_id`, and no `result.outcomes` in `docs/providers/de_sh.md`.
  - Assert required header rows and links (`Request policy`, `rr.policy("de_sh")`, `../request-policies.md#policies-by-provider`, `Station metadata`, `rr.metadata_fields("de_sh")`, `../station-metadata.md#fields-by-provider`), plus links in `docs/README.md`, `mkdocs.yml`, `docs/station-metadata.md`, and `README.md`.
  - Assert packaged catalogue facts (`514` stations, `735` station-product pairs, excluded marine IDs such as `111091` raising `UnknownStationError`, Null-Island `114511` with null `latitude`/`longitude` and `crs="EPSG:4326"`, `114069` *Treia* / *Treene* metadata, and `provider.json` / `rr.describe("de_sh")` leaving scalar `license` and `citation` unset).
  - Assert the 6-column `What you can retrieve` table matches the six documented `(quantity, variant)` rows and verifies each row's unit, frequency, and statistic against `PRODUCT_SPECS` and `physical_facts(product_id, vt)` in `src/rivretrieve/_internal/providers/de_sh/series.py`.
  - Assert all Python code blocks parse with `ast.parse`, execute the offline inspection example with network forbidden, and replay the fetch examples under `@pytest.mark.recorded("maintenance/observations/de_sh/retrieval")` against retained evidence with exact `Output:` verification.

## Important repository facts verified on `port/de-sh` (`0f2b23e9`)

- `docs/request-policies.md:222-223` already renders `de_sh.hsi` and `de_sh.opendata` linking to `providers/de_sh.md` (strict MkDocs build currently aborts with 2 warnings until `docs/providers/de_sh.md` exists).
- `tests/test_documentation.py:271` and `tests/test_reference_contracts.py:238` currently assert `56` service-policy rows while the generator outputs `58`.
- `tests/test_coverage_map.py:398` currently fails on `README.md` (`46` vs `47`) because `docs/scripts/coverage_map.py` dynamically loads `PROVIDER_COUNTRIES` from built-in plugins (`47` providers across `34` countries).
- Retained observation captures already published in `RivRetrieve/verification-evidence` under `maintenance/observations/de_sh/retrieval` include `access_web/de-sh-114069-q-csv`, `access_web/de-sh-114396-w-csv`, `series_web/de-sh-114488-w-csv`, `series_web/de-sh-110046-w-csv`, `series_web/de-sh-114105-w-csv`, `series_web/de-sh-114546-w-csv`, `retrieval_web/de-sh-114511-w-csv`, `retrieval_web/de-sh-114551-q-404`, and the 10 Step 6 verification cohort captures.

## Externally observable evidence of success

1. `pytest --logic-only tests/test_de_sh_documentation.py tests/test_documentation.py tests/test_reference_contracts.py tests/test_coverage_map.py` passes completely on `port/de-sh` (including strict `mkdocs build` with zero warnings and `docs/scripts/metadata_fields.py --check` / `scripts/generate_reference.py --check` clean).
2. Controlled verification via `RivRetrieve-evidence/scripts/verify.py --tests` (selecting `tests/test_de_sh_documentation.py`) replays the documented fetch examples against retained `de_sh` captures and confirms exact stdout parity with the guide's `Output:` blocks, after which ephemeral `verify.py` subdirectories are cleaned per workspace disk hygiene rules.
3. Full `pytest --logic-only` on `port/de-sh` remains green with zero `src/` or `catalogue/` diffs.
4. Implementation PR targets `port/de-sh` (never `main`), undergoes independent review, merges cleanly into `port/de-sh`, and closes Effort `#1772` while leaving `#1780`, `#1301`, and `#870` open.

## Material risks and watchpoints

- **Style drift:** Em dashes or spaced double hyphens sneaking into `docs/providers/de_sh.md` or this vision, or internal identifiers (`product_id`, `result.outcomes`) appearing in prose. Mitigated by automated assertions in `tests/test_de_sh_documentation.py`.
- **Example output mismatch:** Minor formatting or issue-order differences between the guide's `Output:` block and live Polars/RivRetrieve output. Mitigated by generating outputs directly from replayed execution and asserting exact stdout equality in `@pytest.mark.recorded(...)`.
- **Target branch discipline:** Ensure the PR targets `port/de-sh` and never `main`, and ensure `docs/station-metadata.md` is regenerated with the repository's script rather than hand-edited in the generated table region.
