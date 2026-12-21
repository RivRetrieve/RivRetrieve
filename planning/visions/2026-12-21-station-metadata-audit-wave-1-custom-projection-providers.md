# Station Metadata Audit Wave 1: Custom-Projection Providers (7)

- **Associated issue:** [RivRetrieve/RivRetrieve#1428](https://github.com/RivRetrieve/RivRetrieve/issues/1428)
- **Program:** [RivRetrieve/RivRetrieve#1423](https://github.com/RivRetrieve/RivRetrieve/issues/1423) (follows merged Efforts [#1424](https://github.com/RivRetrieve/RivRetrieve/issues/1424), [#1425](https://github.com/RivRetrieve/RivRetrieve/issues/1425), [#1426](https://github.com/RivRetrieve/RivRetrieve/issues/1426), and [#1427](https://github.com/RivRetrieve/RivRetrieve/issues/1427))
- **Verified baselines:**
  - `RivRetrieve` on `origin/main` at `c2888f1b5d499ebf7a37532c691640fea9fca6b3` (v4 `CATALOGUE_FORMAT_VERSION = 4`, wide `station_metadata.parquet`, `metadata_fields.json`, v4 docs and auto-generated website field guides live)
  - `verification-evidence` on `origin/main` at `00de190b5cace3864cf17da57d4f421c6039d375` (uniform `declarations/<provider>/station_metadata.json` contract across all 31 built-in providers, dynamic parity verification in `tests/source/test_station_metadata_sources.py`, legacy `review.json` retired)
- **Completion statement:** Implementing and verifying this vision across `verification-evidence` and `RivRetrieve` completes `#1428` and establishes the curated extra-column precedent for Phase 3 Waves 2–4 (`#1429`–`#1431`). Publishing this vision leaves `#1428` open.

## Problem and Desired Outcome

With Phase 1 and Phase 2 of Program `#1423` complete (`#1424`–`#1427`), RivRetrieve supports wide, typed, verbatim native provider-specific station metadata columns (`rr.metadata(selection, extra=...)`, `rr.metadata_by_provider(...)`) alongside a fixed 10-column shared core, a 14-column field guide (`rr.metadata_fields(...)`) with source-backed `description` and `reference_url`, and uniform per-provider review declarations in `verification-evidence`.

However, the `#1426` cutover preserved only each provider's pre-existing v3 fields (with `description=None` and `reference_url=None` across all declared fields). The **7 built-in providers with custom `station_metadata.py` projections** — `at_ehyd`, `ch_foen`, `fr_hubeau`, `pe_senamhi`, `pl_imgw`, `si_arso`, and `usgs_nwis` — already retain rich unexposed station attributes in their native tables, raw archive captures, and upstream APIs, and `usgs_nwis` still depends on legacy NWIS `sitefile` solely for station metadata while carrying 17 non-USGS partner-agency gauges that complicate its U.S. Public Domain boundary.

**Desired outcome:** Complete a full, evidence-backed station metadata audit across all 7 Wave 1 providers — allowing fresh upstream API/documentation research and live captures into `verification-evidence` to double-check every provider — and deliver:
1. **Curated, verified, native-named typed extra columns** (and any unambiguous core refinements and missing `source_scopes`, notably on `pe_senamhi`) across the eligible Wave 1 providers.
2. **Modernized, USGS-only `usgs_nwis`:** migrate `usgs_nwis` station metadata onto USGS's modern Water Data OGC `monitoring-locations` API (retiring the legacy NWIS `sitefile` metadata dependency where modern OGC covers those quantities with documented units and datums), and filter the `usgs_nwis` provider catalogue to `agency_code == "USGS"` only (dropping the 17 non-USGS partner gauges).
3. **Source-backed field documentation:** populate concise plain-English `description` and official `reference_url` on `StationMetadataField` declarations wherever the agency publishes documentation (leaving `description=None` when undocumented), and explicitly document in `docs/station-metadata.md` and `docs/maintenance/provider-ports.md` that `extra=True` exposes a **curated subset** of each agency's published station attributes rather than an exhaustive mirror.
4. **Updated `verification-evidence` declarations, rebuilt v4 catalogues, provenance, docs, and tests** verified cleanly across both repositories.

## Verified Repository Facts

Snapshot verified on `RivRetrieve@c2888f1b` and `verification-evidence@00de190b`:

| Provider | Gauges | Packaged `station_metadata.parquet` | Currently declared fields | Notable audit surface & constraints |
| --- | ---: | ---: | ---: | --- |
| `at_ehyd` | 746 | 35.5 KB (13 cols) | 5 (`name`, `gewaesser`, `orogr.Einzugsgebiet [km²]`, `messstelle`, `gewasser`) + `source_scopes` | Native schema already carries `messstellenart`, `dienststelle`, `errichtet`, `aufgelassen`, `hd`; raw retained GeoJSON/Stammdaten CSVs may hold more. `Höhe [m ü.A.]` (multi-row time-versioned Pegelnullpunkt history) and `mpua04` (undeclared unit/datum in `messstellen_owf`) are currently withheld. CC BY 4.0. |
| `ch_foen` | 1,341 | 43.5 KB (14 cols) | 6 (`data-name`, `data-hydro-body`, `Catchment size`, `Station altitude`, `name`, `riverName`) + `source_scopes` | `station_api` native schema already carries `siteName`, `catchmentName`, `status`, `adminName`, `adminLevel`, `coverageFrom`, `coverageTo`, `localX`, `localY`, `elevation` (Float64, currently unexposed); 237 retained `station_page` HTML documents currently parse only `"Station altitude"` and `"Catchment size"` out of `<dl>` Station information. Direct FOEN open-use terms (keep direct publisher permission distinct from historical intermediary). |
| `fr_hubeau` | 7,347 | 369.0 KB (20 cols) | 13 across 3 scopes (`hydrometrie/referentiel/stations`, `temperature/station`, `hydrometrie/referentiel/sites`) + `source_scopes` | `NATIVE_SOURCE_COLUMNS` holds 71 columns across hydrometry + temperature; `parse_site_response` reads 9 site columns (`code_site`, `libelle_site`, `altitude_site`, `code_systeme_alti_site`, `surface_bv`, `libelle_cours_eau`, `code_cours_eau`, `uri_cours_eau`, `date_maj_site`) and retained site JSONs may hold more. Official OpenAPI docs (`hydrometry-api-docs`, `temperature-api-docs`) are already retained. Etalab Open Licence. |
| `pe_senamhi` | 771 | 11.5 KB (7 cols) | 3 (`name`, `waterBody`, `altitude`) — **no `source_scopes` yet** | `STATION_SOURCE_SCHEMA` holds 27 registry columns (`legacyStationId`, `typeId`/`typeDescription`, `categoryId`/`categoryDescription`/`categoryAbbreviation`, `conditionId`, `subTypeId`/`subTypeDescription`, `classId`, `receptionTypeId`/`receptionTypeDescription`, `provinceId`, `departmentId`, `districtId`, `zonalDirectionId`, plus DMS coordinate splits); `DETAIL_FIELDS` holds 5 PHISIS fields (`waterBody`, `waterBodyType`, `automaticCode`, `conventionalCode`, `levelType`). `phisis_detail` covers only a subset of stations, so `pe_senamhi` should emit `source_scopes` (`merge_scoped_station_metadata`). Non-open "user's sole responsibility" notice (no inferred open licence). |
| `pl_imgw` | 1,301 | 19.5 KB (8 cols) | 2 (`area`, `gauge_altitude` + `Vertical reference system`) | Mixed IMGW/GRDC provenance: `gauge_name` and `river` are explicitly withheld (`original_and_publication_authority_unestablished`), and the GRDC workbook confirmation forbids adopting other workbook fields. **Keep strictly within current GRDC boundary** (see Settled Decision 4). |
| `si_arso` | 619 | 21.8 KB (16 cols) | 8 across 3 disjoint scopes (`spisek_vodomernih_postaj`, `q_obdobne_stat`, `pov_arhiv_dropdown`) + `source_scopes` | `_parse_spisek_workbook` currently reads only the first 8 columns of `VSE_VP` in `Spisek vodomernih postaj_okt2019.xlsx`; additional columns in `Spisek` and `Q*_obdobne_stat.xlsx` / ARSO sources have not yet been audited. `KOTA "0"` is withheld (`gauge_zero_datum_offset_not_station_elevation`); documented karst/indeterminable sentinels `88888.88` and `99999.99` stay verbatim. CC BY 4.0. |
| `usgs_nwis` | 29,642 | 866.5 KB (11 cols) | 4 (`monitoring_location_name`, `drain_area_va`, `contrib_drain_area_va`, `alt_va` + `alt_datum_cd`) + `source_scopes` | Observations (`fetch.py`) already run 100% on modern Water Data OGC API (`https://api.waterdata.usgs.gov/ogcapi/v1/collections/`). Legacy NWIS `sitefile` (`legacy_sitefile` / `legacy_sitefile_usgs`) is used **only** for station metadata; 623 modern-only gauges have no legacy match (`drainage_area_km2` / `elevation_m` null). Of 29,642 gauges, **29,625** are `USGS-*` and **17** are non-USGS partner agencies (`VA087` × 6, `TX071` × 3, `USIBW` × 3, `USCE` × 2, `USFS` × 1, `CA574` × 1, `IL004` × 1; 102 rows in `station_products.parquet` — 33 `available`, 69 `unavailable`, all 17 selectable). Notably, `CA574-09527500` currently owns `station_id = "09527500"`, making `USGS-09527500` the sole agency-prefixed `station_id` (`"USGS-09527500"`) in the packaged catalogue. |

Additional workspace/repo facts:
- `declarations/<provider>/station_metadata.json` across several Wave 1 providers still contains minor v3 phrasing in `limitations` (e.g., `no_metadata`, `source_null`) that should be cleaned up to match v4 terminology when updated.
- The local sibling checkout `../verification-evidence` may be behind `origin/main` (observed at `7a4ea13` vs. `origin/main` `00de190b` during grilling); branch from fresh `origin/main` before making archive changes.

## Settled Decisions

### 1. Curated Extra-Column Bar (Wave 1 and Precedent for Waves 2–4)

- **Expose a curated, hydrologically and operationally meaningful subset** of each agency's published station attributes in `extra=True`, rather than dumping every raw upstream API column:
  - **Include (when verified and meaningful):** basin/HUC/watershed/water-body classifications, station/site/sensor/monitoring types, owner/operator/measuring-authority/network identifiers, operational status and opening/closing/construction dates, vertical/horizontal datum and accuracy/method metadata, timezone and daylight-saving flags, administrative geography (country/state/province/county/canton/département/commune), secondary/contributing/partial drainage areas, and official cross-reference identifiers (`code_site`, `legacyStationId`, `monitoring_location_id`, etc.).
  - **Omit and record in `withheld_fields`:** pure redundancy and noise — duplicate WGS84 coordinates or DMS degree/minute/second splits, raw GeoJSON geometry blobs, redundant internal `uri_*` links or record-sync timestamps when unhelpful, groundwater-only well-depth/aquifer fields on a river-gauge catalogue (where irrelevant/empty), and lengthy free-text comments where unhelpful or wheel-bloating.
- **Explicitly document curation in user and maintainer docs:** add a clear, factual note in `docs/station-metadata.md` and `docs/maintenance/provider-ports.md` stating that `extra=True` exposes a **curated subset** of each agency's published station metadata (not an exhaustive mirror of every upstream API field), and that omitted upstream fields are tracked in each provider's review declaration.

### 2. Undocumented or Mixed-Datum Physical Quantities

- **Keep undocumented or mixed-definition physical quantities withheld.** Do not expose newly audited physical quantities (elevations, gauge zeros, drainage areas) in `extra=True` if their unit, datum, or physical reference point is undocumented or mixes incompatible definitions across rows (for example, `at_ehyd` `mpua04`, `at_ehyd` multi-row time-versioned `Höhe [m ü.A.]`, and `si_arso` `KOTA "0"`), unless official agency documentation clearly establishes what the field represents.
- When official agency documentation *does* establish what a non-core physical quantity represents (e.g., a documented gauge-zero height, a documented contributing/effective area, or `ch_foen` `station_api.elevation` if documented by FOEN), it may be exposed verbatim in `extra=True` (or mapped to core if it satisfies core's strict unit and unambiguous-meaning rules).
- Pre-existing v3-carried unknown-unit extra fields (such as `fr_hubeau`'s `altitude`, `superficie_topo`, `superficie_reelle`, and `altitude_site`) are retained rather than dropped, and are upgraded with units or core mappings only if fresh official documentation establishes their units and meanings.

### 3. `usgs_nwis` Modernization and USGS-Only Agency Boundary

- **Modernize station metadata onto USGS's OGC `monitoring-locations` API:** inspect USGS's modern Water Data OGC API (`https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations`) and official USGS OGC documentation/schema (capturing fresh responses/docs into `verification-evidence` as needed). If modern OGC `monitoring-locations` covers drainage area, contributing drainage area, altitude, and vertical datum cleanly with documented units and datums, migrate `usgs_nwis` station metadata fully onto modern OGC `monitoring-locations` and **retire the legacy NWIS `sitefile` metadata dependency** (and simplify `usgs_nwis` station metadata/publication code and provenance accordingly). If any audited quantity in modern OGC turns out to be undocumented, missing, or ambiguous compared to legacy `sitefile`, document the exact finding honestly rather than guessing.
- **Drop the 17 non-USGS partner-agency gauges from `usgs_nwis`:** filter the `usgs_nwis` catalogue to **`agency_code == "USGS"` only**, removing the 17 non-USGS stations (`VA087`, `TX071`, `USIBW`, `USCE`, `USFS`, `CA574`, `IL004`; 102 rows in `station_products.parquet`) so the entire `usgs_nwis` provider (discovery, observations, and station metadata) sits unambiguously within USGS-authored U.S. Public Domain (`v0.3.0` breaking changes are explicitly permitted under Program `#1423`). Preserve `"USGS-09527500"` rather than silently reassigning `"09527500"` from the dropped `CA574-09527500` gauge to a different USGS gauge. Update packaged catalogue tables (`stations.parquet`, `station_products.parquet`, `monitoring_locations.json`, `station_metadata.parquet`, `metadata_fields.json`, `croissant.json`, `provenance*`), downstream docs (`docs/providers/usgs_nwis.md`, `docs/index.md` selectable-station count, and any hand-written `docs/station-metadata.md` / `docs/examples/camels-us.md` USGS field examples affected by retiring `legacy_sitefile`), and tests accordingly.

### 4. `pl_imgw` GRDC-Only Disclosure Boundary

- **Keep `pl_imgw` strictly within its current approved GRDC boundary** for `#1428`:
  - `gauge_name` and `river` remain withheld (`original_and_publication_authority_unestablished`).
  - Adopt no additional GRDC workbook fields.
  - Do not expand into direct IMGW public metadata routes (`lista_stacji_hydro.csv` or IMGW hydro API) inside `#1428`; that remains separate work.
  - Audit `pl_imgw`'s two existing fields (`area`, `gauge_altitude` + `Vertical reference system`) for source-backed `description`/`reference_url` (leaving `description`/`reference_url` unset where no public official URL exists, since the GRDC workbook is private archive material and must not be exposed publicly) and verify parity.

### 5. Fresh Upstream Research and Live Downloads

- **Fresh research and live captures are explicitly authorized:** in addition to auditing retained native tables and raw archive captures in `verification-evidence`, conduct a fresh round of upstream API and documentation research across the 7 providers (excluding `pl_imgw`'s GRDC boundary) and capture new official documentation, OpenAPI/schema specifications, and live station-metadata payloads into `verification-evidence` where worthwhile to double- and triple-check every provider's fields, units, datums, and meanings.
- Record all new acquisitions under `verification-evidence`'s intake, receipt, manifest, and collection rules without mutating or deleting historical collections.

### 6. Disclosure Sign-Off and Execution Flow

- **Proceed straight through implementation to PR review** without pausing mid-flight for a separate pre-rebuild field-list approval gate.
- Apply each provider's already-established `publication_basis` for verified non-PII station metadata, and present a clear, scannable per-provider summary in the PR covering:
  - newly exposed columns (and core refinements),
  - intentionally withheld upstream fields and reasons,
  - new `verification-evidence` collections/support documents acquired,
  - explicit callouts for any non-open-licence disclosure boundary (notably `pe_senamhi`'s "user's sole responsibility" notice and `ch_foen`'s direct-FOEN vs. historical-intermediary boundary).

## Scope Boundaries and Exclusions

- **In scope (`#1428`):**
  - Full station-metadata audit (retained inputs + fresh upstream research/captures where worthwhile) for the 7 Wave 1 providers: `at_ehyd`, `ch_foen`, `fr_hubeau`, `pe_senamhi`, `pl_imgw`, `si_arso`, and `usgs_nwis`.
  - Updating each provider's `declarations/<provider>/station_metadata.json` (and any new evidence collections/bindings) in `verification-evidence`.
  - Updating `origins.py` (`StationMetadataField`, `description`, `reference_url`, provenance bindings), `station_metadata.py`, and catalogue builders (`generate_catalogue.py` / `rebuild_catalogue.py`), including `pe_senamhi` `source_scopes` and `usgs_nwis` OGC modernization + `agency_code == "USGS"` filtering.
  - Rebuilding packaged v4 catalogues, `metadata_fields.json`, Croissant descriptors, and Profile 3 provenance for all changed Wave 1 providers using verified archive inputs.
  - Adding the "curated subset" note to `docs/station-metadata.md` and `docs/maintenance/provider-ports.md`, regenerating `docs/station-metadata.md` via `docs/scripts/metadata_fields.py`, updating affected `docs/providers/<p>.md` pages (caveats/counts only, no hand-duplicated field glossaries), and updating/expanding tests across both repositories.
- **Out of scope (owned by sibling Efforts or separate work):**
  - Waves 2–4 providers (`#1429`, `#1430`, `#1431`) and the 7 paused in-flight port branches (`#1432`).
  - Direct IMGW public station metadata for `pl_imgw`.
  - Time-versioned gauge-zero history (`at_ehyd` `Höhe [m ü.A.]`) and package-wide sentinel normalization (`si_arso` `88888.88` / `99999.99`).
  - Public API signature changes to `rr.metadata`, `rr.metadata_by_provider`, or `rr.metadata_fields`, or changes to `CATALOGUE_FORMAT_VERSION = 4`.

## Hard Constraints

- **v4 metadata & documentation policy (`#1424`–`#1427`):**
  - Verbatim native source column names (original spelling and language; no translations or added unit suffixes).
  - Plain Polars scalar dtypes (`Boolean`, `Int8`–`Int64`, `UInt8`–`UInt64`, `Float32`, `Float64`, `String`, `Date`, naive `Datetime`) and single-level `List(<scalar>)` only.
  - `<source_scope>.<source_field>` qualification on intra-provider scope collisions, and `source_scopes: List(String)` on partial multi-source providers.
  - Source-backed plain-English `description` + official `http`/`https` `reference_url` when agency-documented; `description=None` when undocumented (never guess meanings or use placeholder strings).
- **Source fidelity & failure isolation:** Preserve source facts, blanks, placeholders (`"ND"`, `88888.88`, `99999.99`), nulls, and unknowns verbatim. Preserve mandatory source attribution and required legal/licence wording verbatim inside `STATION_METADATA_NOTICE`, while keeping RivRetrieve-authored projection descriptions in `STATION_METADATA_NOTICE` accurate as exposed fields or legacy-conflict handling change (for example, updating `usgs_nwis`'s legacy-conflict sentence if `legacy_sitefile` is retired, and updating `si_arso`/`at_ehyd` summaries when extra columns are added). Never infer units, datums, translations, time zones, or defaults. Malformed or contract-violating metadata raises `FatalContractError`.
- **Evidence security & archive immutability:** Keep controlled source material, private paths, credentials, and raw archive bodies out of `RivRetrieve`, public issues, PRs, logs, caches, and distributions. Never modify or delete historical `verification-evidence` collections or acceptance records.
- **Documentation & repo rules:** Follow `docs/AGENTS.md` (no em dashes, no rhetorical contrastive negation, factual explanatory voice, no internal verification jargon in user-facing prose); keep `docs/station-metadata.md` anchors (`#columns-at-a-glance`, `#fields-by-provider`, `#interpret-elevations`, `#data-rights`) intact; do not modify or suppress `tests/typecheck/nominal_window_misuse.py`.

## Risks and Genuine Uncertainty to Resolve During Implementation

- **USGS modern OGC `monitoring-locations` parity with legacy `sitefile`:** Before deleting `legacy_sitefile` metadata support, verify empirically across all USGS gauges whether modern OGC `monitoring-locations` publishes drainage area, contributing drainage area, altitude, and vertical datum with officially documented units/datums and without unexpected coverage loss relative to legacy `sitefile`. Also verify how dropping the 17 non-USGS gauges interacts with `usgs_nwis` `baseline_locations` (specifically keeping `"USGS-09527500"` distinct from dropped `CA574-09527500`), `retention.json`, `docs/index.md` (`29,387` -> `29,370`), `docs/providers/usgs_nwis.md`, and hand-written legacy-field examples in `docs/station-metadata.md` (`contrib_drain_area_va`, `alt_va` `' 0.00'`) and `docs/examples/camels-us.md`.
- **Fresh live captures vs. roster stability:** On providers where fresh station metadata responses are captured live (such as `at_ehyd`, `ch_foen`, `fr_hubeau`, `pe_senamhi`, `si_arso`, `usgs_nwis`), ensure station-to-metadata joins stay deterministic and provenance-clean without unintended breakage to verified series/product availability claims.
- **Wheel size on `usgs_nwis` (29,625 rows) and `fr_hubeau` (7,347 rows):** Monitor packaged Parquet size growth when curating extra columns on high-row-count providers so wheel size stays reasonable (avoiding high-cardinality free-text blobs and redundant URI columns).
- **Non-open terms and disclosure boundaries:** Confirm that every newly exposed column on `pe_senamhi` stays within the maintainer-approved packaging scope (non-PII station metadata with required SENAMHI attribution), that `ch_foen` keeps direct FOEN sources cleanly separated from any historical intermediary, and that `pl_imgw` never leaks private GRDC workbook details into public `description` or `reference_url`.

## Open to Implementation

- Exact final per-provider curated column lists, Polars dtypes (e.g., parsing ISO date strings into `Date` where lossless and unambiguous vs. retaining verbatim `String` if mixed formats exist), and `withheld_fields` entries based on empirical audit of retained captures and live upstream APIs/docs.
- Whether `usgs_nwis` retires `legacy_sitefile` completely or retains any specific legacy fallback if modern OGC lacks an established field; and whether `usgs_nwis` / `pe_senamhi` custom `station_metadata.py` modules can be simplified (e.g., `pe_senamhi` using `merge_scoped_station_metadata`).
- PR structure across `verification-evidence` and `RivRetrieve` (e.g., one coordinated archive PR + one RivRetrieve PR, or logical grouping) provided cross-repo SHA pins and `verify.py` checks close cleanly.
- Exact wording and placement of the "curated subset" note in `docs/station-metadata.md` and `docs/maintenance/provider-ports.md`.

## Externally Observable Evidence of Success

1. **All 7 Wave 1 providers audited and declared cleanly in `verification-evidence`:** Each of `at_ehyd`, `ch_foen`, `fr_hubeau`, `pe_senamhi`, `pl_imgw`, `si_arso`, and `usgs_nwis` has an updated, schema-valid `declarations/<provider>/station_metadata.json` reflecting the curated exposed columns, documented `withheld_fields` for omitted real upstream fields, v4-accurate `limitations`, and any newly retained documentation/metadata captures registered under proper archive collections.
2. **Curated extra columns, `source_scopes`, and source-backed docs live in `RivRetrieve`:**
   - Curated verified native-named typed extra columns are exposed and readable via `rr.metadata(selection, extra=True)` and `rr.metadata_by_provider(selection)` across the eligible Wave 1 providers (`pl_imgw` stays strictly within its GRDC boundary).
   - `pe_senamhi` emits `source_scopes` distinguishing `station_registry` and `phisis_detail` coverage.
   - `rr.metadata_fields("<provider>")` surfaces concise, source-backed `description` and official `reference_url` for agency-documented fields (and `None` for undocumented fields) across the 7 providers.
3. **`usgs_nwis` modernized and USGS-only:**
   - `rr.find(provider="usgs_nwis")` and `rr.metadata(...)` contain strictly `agency_code == "USGS"` gauges (the 17 non-USGS partner gauges removed), with `docs/providers/usgs_nwis.md` and tests updated to match.
   - `usgs_nwis` station metadata is driven by modern OGC `monitoring-locations` (with legacy `sitefile` retired if modern OGC cleanly supersedes it, or any empirically verified exception documented explicitly).
4. **Documentation current and drift-free:**
   - `docs/station-metadata.md` and `docs/maintenance/provider-ports.md` explicitly note that `extra=True` exposes a curated subset of agency metadata.
   - `docs/station-metadata.md` overview table and collapsible per-provider field guides match `rr.metadata_fields()` (`uv run --frozen python docs/scripts/metadata_fields.py --check` passes), and affected `docs/providers/*.md` pages reflect updated counts/caveats without hand-duplicating field glossaries.
5. **Cross-repo verification passes cleanly:**
   - In `verification-evidence`: `uv run --isolated --frozen python -B -m pytest -q` passes, and `verify.py` running `tests/source/test_station_metadata_sources.py` (plus provider-specific catalogue/metadata governing checks for all 7 Wave 1 providers) passes against the reviewed `RivRetrieve` commit with zero skips or parity failures.
   - In `RivRetrieve`: `uv run --frozen pytest --logic-only`, `uv run --frozen ruff format --check`, `uv run --frozen ruff check`, `uv run --frozen ty check src`, `uv run --frozen python docs/scripts/metadata_fields.py --check`, and `uv run --frozen python scripts/generate_reference.py --check` all pass cleanly.
