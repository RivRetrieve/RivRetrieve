# Station Metadata Core Redesign: Data Model, Public API, and Publication Contract

- **Associated issue:** [RivRetrieve/RivRetrieve#1424](https://github.com/RivRetrieve/RivRetrieve/issues/1424)
- **Program:** [RivRetrieve/RivRetrieve#1423](https://github.com/RivRetrieve/RivRetrieve/issues/1423) (prior design context in [#602](https://github.com/RivRetrieve/RivRetrieve/issues/602) and [#1385](https://github.com/RivRetrieve/RivRetrieve/issues/1385))
- **Target release & branch:** `v0.3.0` (breaking changes explicitly allowed) on `main` (verified at `17f766b06cf5f9c6e63cf4d7ede9b690cea2c22c`)
- **Completion statement:** Implementing and verifying this vision completes `#1424` and unblocks `#1425`, `#1426`, `#1427`, and `#1428`–`#1432`. Publishing this vision leaves `#1424` open.

## Problem and Desired Outcome

RivRetrieve's current station metadata layer stores a 4-role, JSON-encoded long EAV table (`station_metadata.parquet`) with four rigid concepts (`station_name`, `water_body_name`, `drainage_area`, `elevation`). Across the 31 built-in providers on `main` (`17f766b0`), that representation has four structural problems:

1. **Rich agency fields have nowhere to live.** Opening/closing dates and measuring authority (`uk_nrfa`), owner/operator (`dk_vanda`), German/Ladin/English station names (`it_bolzano`), and `uk_ea`'s 13 extra station fields plus multi-valued `label` and `riverName` ([#602](https://github.com/RivRetrieve/RivRetrieve/issues/602)) cannot be surfaced without violating the 4-role schema.
2. **Summary output is awkward and lossy.** Quantities are stored as `List(String)` containing JSON scalar text (for example, `["\"1088.00\""]` at `ba_fhmzbih` `2010` or `['1129.0', '1130.0']` at `ca_eccc` `05AA003`), requiring aligned list explodes and `json.loads`. Provider-specific formatting rules (`_INLINE_QUANTITY_FIELDS`, `_PADDED_QUANTITY_FIELDS`) are hardcoded in `src/rivretrieve/_internal/station_metadata.py:62-68`.
3. **Disagreement drops station names.** Requiring `n_unique == 1` (`src/rivretrieve/_internal/station_metadata.py:539`) collapses summary `station_name` to `null` on **137 of 764** `de_pegelonline` stations (for example, `"VOSSWINKEL OP"` vs. `"VOßWINKEL OP"` at `09b422f7-3c5e-42f1-8680-ffd8fe381b86`) and **51 of 275** overlapping `at_ehyd` stations.
4. **Heavy EAV padding and rigid publication coupling.** Of **483,704** total rows for **100,562** unique gauges (**2.66 MiB**), **125,556** rows (**26.0%**) are dummy `no_metadata` placeholders (`fr_hydroportail` is 100% padding, `au_bom` is 75%). Meanwhile, `CATALOGUE_FORMAT_VERSION = 3` (`src/rivretrieve/_internal/catalogues/artifact.py:49`), hardcoded `"catalogue_format_version": 3` (`src/rivretrieve/_internal/catalogues/publication.py:197`), JSON-scalar validation (`publication.py:293,332`), and Croissant's scalar-only `station_metadata` loop (`src/rivretrieve/_internal/catalogues/descriptor.py:151,333-348`) tightly lock the repository to the 14-column EAV shape.

**Desired outcome:** Deliver the breaking **v0.3.0** station metadata core redesign combining:
- a fixed, harmonized **shared core** schema (10 scalar columns, one row per gauge, units directly in physical column names);
- **verbatim native-named, typed provider-specific columns** (no translated names, no lost native values, including `Date` and single-level `List(<scalar>)`);
- a compact **field guide** (`rr.metadata_fields`) replacing the long `view="source"` table;
- updated field declarations, Profile 3 provenance bindings, Croissant descriptor support for typed scalars and lists, and format version `4` — landed cleanly on `main` behind a bounded temporary v3 read compatibility shim so all 31 existing v3 catalogues remain green until `#1426` migrates them in one pass and deletes the shim.

This aligns station metadata with RivRetrieve's existing core-plus-typed-columns pattern in `src/rivretrieve/_internal/source_annotations.py` (`ObservationResult.data` / `to_polars(annotations=...)` / `rr.series(..., annotations=...)` / `rr.annotations(...)`).

## Verified Repository Facts (`main` at `17f766b0`)

- **31 built-in providers** package `catalogue/station_metadata.parquet` (total `2,789,361` bytes = `2.66 MiB`, `483,704` rows, `100,562` unique gauges: `317,029` `value`, `41,119` `source_null`, `125,556` `no_metadata` = `26.0%`). Note: PR `#1434` (`2c638401..17f766b0`) touched only `web/station-explorer/package*.json`.
- **10 of 31 providers** expose more than one `(source_scope, source_field)` for the same role across four patterns:
  - *Co-equal / distinct concepts:* `ca_eccc` (`DRAINAGE_AREA_GROSS` vs. `DRAINAGE_AREA_EFFECT`), `usgs_nwis` (`drain_area_va` vs. `contrib_drain_area_va`), `no_nve` (`drainageBasinArea`, `drainageBasinAreaNorway`, `transferAreaIn`, `transferAreaOut`; `riverName`, `lakeName`, `reservoirName`), `fi_syke` (`VesalNimi` vs. `PaaVesalNimi`), `fr_hubeau` temperature scope (`libelle_cours_eau` vs. `libelle_masse_eau`; `superficie_topo` vs. `superficie_reelle`).
  - *Same-record aliases:* `de_pegelonline` (`longname` vs. `shortname`, 137 disagreeing station names; `water_longname` vs. `water_shortname`, 270 disagreeing water-body names).
  - *Overlapping multi-scope sources:* `at_ehyd` (275 overlapping gauges; 51 disagree on name, 11 on river), `ch_foen` (256 overlapping), `fr_hubeau` hydrometry (`stations` vs. `sites`, 6,442 matched and 33 unreturned).
  - *Disjoint / non-overlapping partitions:* `si_arso` (617 / 1 / 1 rescue partitions), `it_bolzano` (52 active `v1_stations` + 3 retired `wfs_gauging_stations`; 0 disagreeing names; German/Ladin/English names remain in the native table only).
- **Separate multi-valued case (`uk_ea`, [#602](https://github.com/RivRetrieve/RivRetrieve/issues/602), not yet on `main`):** single field holding multiple values (`1` `label` and `83` `riverName` entries in the 19 Dec 2026 listing), plus 13 unexposed station fields (`status`, `statusReason`, `dataQualityMessage`, `dateOpened`, `dateClosed`, `stationGuid`, `wiskiID`, `RLOIid`, `rloiStationLink`, `stationReference`, `nrfaStationID`, `nrfaStationURL`, `colocatedStation`).
- **4 partial-coverage multi-source providers:** `at_ehyd`, `ch_foen`, `fr_hubeau`, and `usgs_nwis`.
- **Intra-provider overlapping same-name scope collision:** currently only `fr_hubeau` publishes `libelle_cours_eau` in both `hydrometrie/referentiel/stations` and `hydrometrie/referentiel/sites` on the same station.
- **Exact core-name native collisions:** `it_piemonte` already uses native field names `station_name`, `water_body_name`, and `elevation_m`.
- **7 custom `station_metadata.py` modules:** `at_ehyd`, `ch_foen`, `fr_hubeau`, `pe_senamhi`, `pl_imgw`, `si_arso`, `usgs_nwis`. The remaining 24 providers use the default shared builder in `src/rivretrieve/_internal/catalogues/station_metadata.py`.
- **Zero-field providers:** `fr_hydroportail` (6,409 gauges) and `th_thaiwater` (825 gauges) declare `STATION_METADATA_FIELDS = ()`.
- **Key tight-coupling touchpoints:**
  - `src/rivretrieve/_internal/catalogues/artifact.py:49` (`CATALOGUE_FORMAT_VERSION = 3`) and hardcoded `publication.py:197` (`"catalogue_format_version": 3`).
  - `src/rivretrieve/_internal/catalogues/publication.py:293,332` (`_validate_native_metadata_projection`, `_bind_catalogue_build_inputs`) hardcode JSON-scalar checks, `metadata.*` / `*.datum` bindings, `("origins.py", "STATION_METADATA_FIELDS")`, `"project_station_metadata"`, and `"associate_elevation_datum"`.
  - `src/rivretrieve/_internal/catalogues/descriptor.py:151,333-348` maps `SOURCE_METADATA_SCHEMA` with `_data_type()` (no `pl.List` support outside `_evidence_record_sets()`).
  - `src/rivretrieve/_internal/catalogues/store.py` defines unused `scan_station_metadata()`; runtime `rr.metadata()` currently reads Parquet directly in `src/rivretrieve/_internal/discovery.py`.
  - Downstream scripts and tests tightly coupled to the 14-column `SOURCE_METADATA_SCHEMA` / `STATION_METADATA_SCHEMA` / `metadata.*` tail ordering: `docs/scripts/generate_station_catalogue.py`, `docs/scripts/metadata_fields.py` (invoked by `docs/hooks.py`), `tests/_provenance.py` (and its inlined copy in `tests/test_packaging_carries_catalogues.py`), `tests/test_station_metadata.py`, `tests/test_station_metadata_packaging.py`, `tests/test_station_metadata_areas.py`, `tests/test_catalogue_descriptor.py`, `tests/test_catalogue_build_provenance.py`, `tests/test_station_catalogue_export.py`, `tests/test_documentation.py`, and `tests/benchmarks/catalogue_discovery.py`.

## Settled Decisions

### 1. Public API (`rivretrieve` top-level exports)

- **`rr.metadata(selection, *, extra: bool | str | Sequence[str] = False) -> pl.DataFrame`**
  - Default (`extra=False`) always returns the fixed 10-column **shared core** schema, working identically for 1 to 31 providers (one row per selected gauge, sorted deterministically by `provider_id`, `station_id`). Empty selections preserve the schema.
  - Passing `extra=True`, a single column name, or a sequence of column names attaches provider-specific typed columns on **single-provider** selections and raises `MultiProviderSelectionError` if the selection spans more than one provider.
  - **`extra=True` deduplication rule:** appends all non-core provider columns **plus** any core-mapped native column whose raw representation, unit, or value differs from the harmonized core column (for example, `usgs_nwis` `drain_area_va` in `sq mi`, `alt_va` padded text in `feet`, `ba_fhmzbih` `"1088.00 km²"`, `pl_imgw` `"ND"`, `uk_ea` `List(String)`). Lossless 1:1 copies (for example, `uk_nrfa` `name` -> `station_name` or `it_piemonte` `elevation_m`) are **not** duplicated in `extra=True`, though every declared native field remains mapped in `rr.metadata_fields`.
  - Explicit `extra=<name or sequence>` selects from the provider's exposed extra columns and raises a clear `ValueError` on unknown names (pointing to the mapped core column when a lossless 1:1 core-mapped native name is requested).
- **`rr.metadata_by_provider(selection, *, extra: bool | str | Sequence[str] = True) -> dict[str, pl.DataFrame]`**
  - Multi-provider companion (mirroring `rr.fetch_by_provider`), returning one DataFrame per routed provider keyed by `provider_id`, defaulting to `extra=True`.
- **`rr.metadata_fields(target: _Selection | str | None = None) -> pl.DataFrame`**
  - Replaces `rr.metadata(..., view="source")`, which is retired.
  - Returns a compact field-guide table (one row per declared field per provider; mirrors `rr.annotations(...)`) with columns covering `provider_id`, `column` (native field name, or qualified column name when colliding), `core_column` (mapped shared core column or `null`), `in_extra` (or equivalent boolean indicator), `dtype`, `source_unit`, `datum`, `datum_column`, `source_scope`, `support_fact`, `datum_support_fact`, and optional `description` / `reference_url`.
  - Accepts a selection, a single `provider_id` string, or `None` (all built-in providers).

### 2. Shared Core Schema (10 fixed columns)

| Column | Polars dtype | Meaning |
| --- | --- | --- |
| `provider_id` | `String` | Built-in provider identifier. |
| `station_id` | `String` | Station identifier (leading zeros preserved). |
| `station_name` | `String` | Unambiguous primary station name, or `null`. |
| `water_body_name` | `String` | Unambiguous primary water-body name, or `null`. |
| `latitude` | `Float64` | Canonical catalogue latitude, unchanged. |
| `longitude` | `Float64` | Canonical catalogue longitude, unchanged. |
| `crs` | `String` | Canonical catalogue CRS, or `unknown`. |
| `drainage_area_km2` | `Float64` | Total (gross) catchment area converted to `km2`, or `null`. |
| `elevation_m` | `Float64` | Single unambiguous elevation converted to `m`, or `null`. |
| `elevation_datum` | `String` | Published datum label or code verbatim (never shifted), or `null`. |

- **Units in column names apply to shared core only** (`drainage_area_km2`, `elevation_m`). Provider-specific column names remain strictly verbatim (no unit suffixes appended).
- **Objective harmonization only:** convert known length/area units (`sq mi` -> `km2`, `feet` -> `m`) and parse unambiguous numeric text (decimal commas, inline units, leading padding) via declarative field conversion rules — retiring hardcoded `_INLINE_QUANTITY_FIELDS` and `_PADDED_QUANTITY_FIELDS` from core.
- **No guessing on unknowns, conflicts, or multi-valued fields:** unknown-unit fields (`br_ana` `Area_Drenagem`, `Altitude`), non-numeric placeholders (`"ND"`), conflicting multi-scope values (`at_ehyd`'s 51 disagreeing names / 11 rivers), and multi-valued fields (`uk_ea`'s 83 `riverName` / 1 `label`) stay **`null` in core** while retaining every native value verbatim in provider columns.
- **Drainage area convention:** core `drainage_area_km2` specifically means **total (gross) catchment area** (`ca_eccc` `DRAINAGE_AREA_GROSS`, `usgs_nwis` `drain_area_va`, `no_nve` `drainageBasinArea`). Effective, contributing, partial, and transfer areas (`DRAINAGE_AREA_EFFECT`, `contrib_drain_area_va`, `drainageBasinAreaNorway`, `transferAreaIn`, `transferAreaOut`) live verbatim in provider columns.
- **Primary name aliases:** unambiguous primary fields populate core (for example, `de_pegelonline` `longname` -> `station_name`, recovering 137 previously dropped names; `shortname` remains in provider columns).
- **Elevation reference points:** `elevation_m` + `elevation_datum` accepts any provider with one unambiguous elevation in known length units (leaving `elevation_m = null` when a provider publishes two distinct known-unit elevation fields) without inventing a synthetic RivRetrieve reference-point taxonomy. `rr.metadata_fields` identifies the agency's underlying field.

### 3. Provider-Specific Typed Columns & Scope Handling

- **Naming:** strictly **verbatim native source field names** (original spelling and language). No translations or added unit suffixes.
- **Intra-provider scope collisions:** when two overlapping sub-sources on the same station share an identical native field name (currently only `fr_hubeau`'s `libelle_cours_eau` across `hydrometrie/referentiel/stations` and `hydrometrie/referentiel/sites`), qualify **only** the colliding columns as `<scope>.<field>` (preserving exact `source_scope` and `source_field` in `rr.metadata_fields`). Non-colliding columns stay verbatim.
- **Supported Polars dtypes:** reuse the exact dtype vocabulary from `src/rivretrieve/_internal/source_annotations.py`: scalars (`Boolean`, `Int8`–`Int64`, `UInt8`–`UInt64`, `Float32`, `Float64`, `String`, `Date`, naive microsecond `Datetime`) and single-level lists (`List(<scalar>)`, such as `List(String)` for `uk_ea`).
- **Distinguishing absence vs. source null:**
  - Provider-level absence (`no_metadata`) is represented by the column not existing in that provider's schema / `rr.metadata_fields`.
  - For the 4 partial-coverage multi-source providers (`at_ehyd`, `ch_foen`, `fr_hubeau`, `usgs_nwis`), expose a per-station scope-membership column (for example, `source_scopes: List(String)`) alongside provider columns so `source_null` (sub-source answered null, as at `fr_hubeau` `1011000201`) stays distinguishable from sub-source absence (as at `fr_hubeau` `A430000201`, one of 33 gauges absent from `sites`).

### 4. Declarations, Provenance, Croissant, Format v4, and Cutover Shim

- **Field declarations:** replace `MetadataField` with a clean typed declaration supporting core column mapping, declarative parsing/unit conversion, `datum` / `datum_column` + `datum_support`, `source_scope`, `source_facts`, `support_facts`, and **optional** `description` / `reference_url` (kept optional in `#1424` so `#1427` can settle provider-column documentation policy without blocking `#1424` or `#1426`). Design the declaration shape cleanly so `#1425`'s unified per-provider review contract can consume it directly.
- **Profile 3 provenance:** preserve `metadata.*` and `*.datum` fact bindings linked to non-runtime source acquisitions and verified against `provenance_facts.parquet`.
- **Croissant descriptor:** extend `src/rivretrieve/_internal/catalogues/descriptor.py` to emit typed scalar and `List(<scalar>)` (`isArray: true`, `arrayShape: "-1"`) fields cleanly in `croissant.json` and pass offline `mlcroissant` + RDF validation.
- **Format version bump:** bump `CATALOGUE_FORMAT_VERSION` from `3` to `4` in `artifact.py` and replace the hardcoded `3` in `publication.py:197` with `CATALOGUE_FORMAT_VERSION`.
- **Temporary v3 read compatibility shim:** ship `#1424` with a bounded temporary v3 read shim so all 31 existing v3 packaged catalogues continue to work cleanly on `main` while `#1425` lands. `#1426` migrates all 31 providers to v4 in one pass and deletes the shim.

## Empirical Experimentation & Open Implementation Discretion

To avoid guessing and let implementation hone `#1424` on measured evidence before `#1425`/`#1426` freeze the contract across all 31 providers, the implementing agent is explicitly empowered to run and report two bounded experiments inside `#1424`:

1. **Physical on-disk v4 layout benchmark:** benchmark candidate v4 layouts (for example, single wide `station_metadata.parquet` per provider vs. split core + provider Parquet vs. merging core columns into `stations.parquet`, plus where the per-provider field catalog lives) using `tests/benchmarks/catalogue_discovery.py` — measuring cold-process latency, delta peak RSS, total disk/wheel size, Polars predicate pushdown, and `mlcroissant` load/validation overhead with `List` and `Date` columns. Choose the winning layout on measured proof.
2. **Pilot ergonomics spike:** exercise the new declaration, build, publication, Croissant, and public query APIs end-to-end on 3–4 gnarly pilot providers (for example, `no_nve`, `de_pegelonline`, `uk_nrfa`, `fr_hubeau`, plus a synthetic or `uk_ea`-style `List(String)` case) in tests / temporary local builds — without cutting over the 31 committed catalogues — to catch schema, collision, datum, or API ergonomics friction before finalizing the `#1424` PR.

**Open to the implementing agent:**
- Winning physical v4 file layout (chosen via the benchmark above).
- Internal class, module, and helper decomposition (including whether `source_annotations.py` dtype parsing is shared directly).
- Declarative numeric / inline-unit / padding parser design.
- Exact `source_scopes` column naming/encoding for partial multi-source providers.
- Exact field-catalog storage mechanism (for example, sidecar JSON vs. Parquet vs. Croissant/metadata header) provided discovery stays fast and never touches `provenance*` files.
- Temporary v3 shim boundary (cleanly isolated so `#1426` can delete it in one diff).

## Scope Boundaries and Exclusions

- **In scope for `#1424`:** new data model, shared core + typed provider column runtime API (`rr.metadata`, `rr.metadata_by_provider`, `rr.metadata_fields`, retiring `view="source"`), typed field declaration + declarative harmonization rules, publication/provenance/Croissant v4 support, `CATALOGUE_FORMAT_VERSION = 4`, temporary v3 compatibility shim keeping all 31 committed catalogues green, layout benchmark + pilot spike, and updated tests / script contracts needed for `#1424`'s code to pass CI cleanly.
- **Out of scope (owned by sibling Efforts):**
  - `#1425` — unified per-provider review declarations in `verification-evidence` and retiring hardcoded provider tuples.
  - `#1426` — migrating all 31 built-in providers (origins, 7 custom `station_metadata.py` modules, packaged catalogues, provenance), retiring legacy `review.json`, and deleting the temporary v3 shim.
  - `#1427` — settling provider-column documentation policy and refreshing user/maintainer docs (`docs/station-metadata.md`, `docs/maintenance/provider-ports.md`, etc.).
  - `#1428`–`#1431` — full 31-provider station-metadata audit waves.
  - `#1432` — aligning paused colleague provider-port branches.
  - `#1411` — canonical observation sort order (unrelated).

## Hard Constraints

- **Source fidelity:** preserve source facts, vocabulary, blanks (`""`), placeholders (`"ND"`), nulls, unknowns, and `STATION_METADATA_NOTICE` verbatim. Never infer translations, units, datums, time zones, or source judgement.
- **Failure isolation:** malformed or contract-violating packaged metadata raises `FatalContractError` regardless of caller issue policy.
- **Offline, decoupled discovery:** `rr.metadata`, `rr.metadata_by_provider`, and `rr.metadata_fields` work 100% offline, never import observation fetch/parse or bulk-store modules, and never open `provenance*` files during routine discovery.
- **Clean downstream contracts:** keep `docs/scripts/generate_station_catalogue.py`, `docs/scripts/metadata_fields.py` (`docs/hooks.py`), `tests/_provenance.py` (and wheel verification in `tests/test_packaging_carries_catalogues.py`), and `tests/test_catalogue_descriptor.py` working cleanly through the v3 shim and ready for `#1426`'s v4 cutover. Do not modify or suppress `tests/typecheck/nominal_window_misuse.py`.
- **Evidence security:** keep controlled source material and credentials out of public repositories, logs, caches, artifacts, and distributions.

## Externally Observable Evidence of Success

1. `rr.metadata(selection)` returns the fixed 10-column shared core schema (`provider_id`, `station_id`, `station_name`, `water_body_name`, `latitude`, `longitude`, `crs`, `drainage_area_km2`, `elevation_m`, `elevation_datum`) across 1..31 providers, including empty selections.
2. `rr.metadata(selection, extra=...)` attaches typed verbatim native columns on single-provider selections (no lossless 1:1 duplicates under `extra=True`, explicit `extra=[...]` errors clearly on unknown or lossless-core-mapped names, raises `MultiProviderSelectionError` on >1 provider), and `rr.metadata_by_provider(selection)` returns `dict[str, pl.DataFrame]` defaulting to `extra=True`.
3. `rr.metadata_fields(target)` replaces `view="source"` across selections, provider IDs, and `None`, exposing column/core mappings, `in_extra`, dtypes, units, datums, scopes, provenance support links, and optional descriptions/URLs.
4. End-to-end v4 build -> validate -> `croissant.json` (`mlcroissant` + RDF) -> read tests pass for pilot fixtures covering: scalar types including `Date` and naive `Datetime`, single-level `List(String)` (multi-valued `uk_ea`-style field leaving core `null`), declarative inline-unit / decimal-comma / leading-padding / `sq mi` / `feet` harmonization, total-vs-contributing area (`no_nve` / `ca_eccc` / `usgs_nwis`), primary name alias recovery (`de_pegelonline` `longname` vs. `shortname`), multi-scope conflict -> `null` core + `<scope>.<field>` collision qualification (`at_ehyd` / `fr_hubeau`), partial-coverage `source_scopes` distinction (`source_null` vs. absent sub-source), and `FatalContractError` on malformed inputs.
5. `CATALOGUE_FORMAT_VERSION` is `4` with no hardcoded `3` left in `publication.py`; the temporary v3 compatibility shim keeps all 31 existing v3 catalogues green under existing discovery, docs-hook, descriptor, and packaging checks, and is clearly isolated/marked for removal in `#1426`.
6. Benchmark results comparing candidate v4 layouts via `tests/benchmarks/catalogue_discovery.py` (cold-process latency, delta peak RSS, disk size, zero `provenance*` opens, and `mlcroissant` validation timing) are recorded in the implementation PR with rationale for the chosen layout, alongside pilot spike takeaways.
7. Repository verification passes: `uv run pytest --logic-only`, `uv run ruff format --check`, `uv run ruff check`, `uv run ty check src`, plus relevant docs checks (`docs/scripts/metadata_fields.py --check` if touched).
