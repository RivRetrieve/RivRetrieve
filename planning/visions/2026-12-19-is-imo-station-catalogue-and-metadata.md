# Iceland: Icelandic Meteorological Office (`is_imo`) — station catalogue and metadata

Deliver a reproducible offline station catalogue, source-backed station
metadata, and `CatalogueOnly()` registration for the Icelandic Meteorological
Office (*Veðurstofa Íslands*, `is_imo`) on `port/is-imo`. Users and downstream
Efforts can discover Iceland's public river gauges offline, inspect verified
coordinates, station names, river names, licence/attribution provenance, and
station-product associations (including published record bounds and explicit
unavailability for empty placeholder series) with zero network access.

Verified completion of the Step 2 work below completes
[#1389](https://github.com/RivRetrieve/RivRetrieve/issues/1389), Step 2 of
[Program #1299](https://github.com/RivRetrieve/RivRetrieve/issues/1299)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 2 of the provider-port guide](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/station-metadata.md](../../docs/station-metadata.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), and the
completed [Step 1 vision](2026-12-19-is-imo-source-scope-and-access.md)
([#1388](https://github.com/RivRetrieve/RivRetrieve/issues/1388)).

In `RivRetrieve/RivRetrieve`, target `port/is-imo` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's own `main` branch and archive-intake conventions.

## Inputs and offline reproducibility

Build the canonical catalogue strictly offline from verified retained originals
only, with **zero new live HTTP requests** during Step 2 or during
`generate_catalogue.py` execution:

1. **Reuse verified Step 1 collection (`is_imo-access-2026-12-19-v1`):**
   - Release `489028355` in `RivRetrieve/verification-evidence` (manifest SHA-256
     `e5d6489ed855d471707a2dd9f6ae635c0e72d64998b95de94a848d1d66e56bd8`,
     registered on `main` in `RivRetrieve/verification-evidence#245`, commit
     `692944fc9d8f2500e22262b2840b5773155aa660`) already retains all inputs
     needed for Step 2:
     - `web/is-imo-config.body` (`config/config.json`: verbatim Icelandic and
       English `CC BY 4.0` / Act No. 45/2018 terms, `external_web_visible ==
       true` view filters, explicit `"key": "EPSG:4326"` declaration, and
       field labels);
     - `web/is-imo-filter-discharge.body` (`surface_water_discharge.parquet`),
       `web/is-imo-filter-level.body` (`surface_water_level.parquet`), and
       `web/is-imo-filter-temperature.body`
       (`surface_water_temperature.parquet`);
     - `web/is-imo-qualities.body` (`qualities.parquet`, carried for Step 3).
   - Every shared station attribute (`station_name`, coordinates, `river`,
     `catchment_size`, `station_elevation`, `owner`, `active`) is 100%
     consistent across all three retained filter Parquets for every shared
     `station_no`.
2. **Build and archive derived `native.parquet` and private declarations:**
   - Generate `native.parquet` deterministically offline from the three
     retained filter Parquets in `is_imo-access-2026-12-19-v1`, applying the
     mandatory `external_web_visible == true` filter and non-river exclusions
     (`V459`, `V416`) so **no hidden `external_web_visible != true` rows ever
     enter derived native inputs or packaged artifacts**.
   - Publish the derived native table as a private collection (e.g.,
     `is_imo-catalogue-native-2026-12-19-v1`) in
     `RivRetrieve/verification-evidence`, register it in
     `inventory/collections.json`, and verify byte-identical retrieval via
     independent `archive fetch`.
   - Add `declarations/is_imo/catalogue.json`, add `is_imo`'s reviewed
     station-metadata entry to `declarations/station_metadata/review.json`,
     add the private archive bindings and tests required for controlled
     `verify.py --catalogue-inputs` certification, and extend the continuing
     private research record `research/is-imo-source-access.md` with the Step 2
     catalogue counts, metadata audit, exclusions, and certification results.

## Station universe, identity, and coordinates

- **Primary station identity:** Use IMO's exact `station_no` as `station_id`
  (`Field(NativeColumn("station_no"))`), matching RivRetrieve's existing
  KISTERS providers (`au_bom`, `be_wal`, `ie_opw`). `station_no` is 1-to-1 with
  IMO's internal integer `station_id` while exposing the human-readable codes
  shown on IMO's portal (`V45`, `V198`, `vhm60`, etc.).
- **Keep `V*` gauges and the 6 `vhm*` site-level entries separate:** All 6
  `Cmd_U_FULL_SITE` discharge entries (`vhm19`, `vhm60`, `vhm150`, `vhm162`,
  `vhm218`, `vhm235`) share coordinates (`0.0 m`) and `site_no` with a `V*`
  station (`V449`, `V504`, `V550`, `V289`, `V418`, `V335`), but represent
  multi-decade site-wide spliced discharge records sometimes named after older
  locations (e.g., `vhm 60 Eystri-Rangá, Tungufoss` vs. `V504 Eystri-Rangá,
  Krappi`), and `vhm19` + `V449` both publish discharge (`1956–2026` vs.
  `2026-10–present`). By settled maintainer scope, retain IMO's exact
  `station_no` without merging `vhm*` onto `V*` or keying on `site_no` (which
  also groups geographically distinct stations such as `V543` and `V579` under
  `vhm107`).
- **Mandatory visibility guardrail:** Strictly filter
  `external_web_visible == true` across all three source Parquets (excluding
  `58` hidden discharge rows, `76` hidden level rows, and `31` hidden
  temperature rows). Never include or disclose hidden rows in `native.parquet`,
  packaged catalogues, tests, docs, or public issues.
- **Explicit non-river exclusions:** Exclude the two non-river water bodies
  present in `surface_water_*`:
  - **`V459`** (*Kleifarvatn; Syðri-Stapi* — Lake Kleifarvatn, stage only,
    `river = "---"`).
  - **`V416`** (*Jökulsárlón II* — Jökulsárlón glacial lagoon, stage and water
    temperature).
  *(Other names containing `-vatn` or `-lón` such as `Eldvatn`, `Vatnsdalsá`,
  `Haukadalsá`, and `Kreppa, Lónshnjúkur` are rivers and remain included.)*
- **Benchmark gauges retained:** Keep both active `'0 mælir'` benchmark river
  gauges (`V321` *Ytri-Rangá, Árbæjarfoss* and `V68` *Tungufljót, Faxi*), which
  both publish continuous records through `2026-12-19`.
- **Canonical station count and coordinates:** **67 public river stations**
  (`61` `V*` gauges + `6` `vhm*` site-level entries). All `67/67` carry native
  decimal `station_latitude` (`63.4376` to `66.1981`) and `station_longitude`
  (`-23.2082` to `-14.4859`) with 0 nulls and no coordinate reprojection
  required. Declare `crs = Documented(DocumentedValue("EPSG:4326"), ...)`
  backed verbatim by retained `is-imo-config.body` (`"key": "EPSG:4326"`,
  `"Lat/Long (EPSG:4326)"`).

## Station metadata (settled v1 projection and withholdings)

Publish only trustworthy, source-evidenced metadata roles through the shared
`station_metadata` path (`MetadataField` in `origins.py`), and withhold fields
with proven corruption or unestablished units/datums:

- **Published:**
  - `station_name`: mapped from `station_name` (**`67/67`** populated).
  - `water_body_name`: mapped from `river` (**`52/67`** populated; normalize
    IMO's `"---"` placeholder on `V486`, `V574`, and `V633` to `null` during
    `native.parquet` materialization so `build_station_metadata` projects the
    native column verbatim without a custom wrapper, alongside the `12` source
    nulls — `6` `V*` gauges plus the `6` `vhm*` entries; document this
    normalization in `STATION_METADATA_NOTICE`).
- **Withheld in v1 (documented transparently in `STATION_METADATA_NOTICE`,
  `declarations/station_metadata/review.json`, and
  `research/is-imo-source-access.md`):**
  - `drainage_area` (`catchment_size`): Even though `config.json` labels
    `catchment_size` as `Area (km²)`, auditing all 67 stations against IMO's
    own `station_remark` text proved severe upstream copy-paste / alphabetical
    forward-fill errors across ≥12 stations (e.g., six distinct rivers `V411`,
    `V412`, `V413`, `V414`, `V418`, `V431` all report `390.0 km²` while IMO's
    own remarks state `387`, `149`, `637`, `142`, `518`, and `570 km²`; `V408`
    reports `42.68 km²` copied from `V38` vs. remark `580 km²`; `V486` reports
    `728.32 km²` copied from `V48` vs. remark `377 km²`; `V77` `1468.69` vs.
    `2677 km²`; `V89` `46.27` vs. `166 km²`), plus `7` `0.0` missing sentinels.
    Withholding `drainage_area` prevents silently serving corrupted catchment
    areas into downstream hydrological calculations.
  - `elevation` (`station_elevation`): Labeled `"Elevation"` / `"Hæð yfir sjó"`
    in `config.json` with **no stated unit and no vertical datum**, plus `9`
    `0.0` missing sentinels (including inland stations).
- **Agency correspondence:** Do not send external correspondence during Step 2.
  Revisit drafting one concise, maintainer-approved email to IMO after Step 3
  (`#1390`) so the `catchment_size` bug report, elevation unit/datum question,
  and any Step 3 semantic questions can be raised together without blocking v1.

## Products, station-product associations, and Step 3 boundary

Across the 67 public river stations, every `(station_no, stationparameter_name,
ts_shortname)` tuple is 100% unique (0 within-product duplicates), spanning
**`11` distinct `(stationparameter_name, ts_shortname)` products** and
**`198` published station-series rows**: **`187` `availability="available"`**
(with `published_record_start_date` and `published_record_end_date` from
`ts_first_timestamp` / `ts_last_timestamp`) and **`11`
`availability="unavailable"`** (where `ts_first_timestamp` is null and the Zarr
store has `shape=[0]`, recorded with an explicit `availability_reason` rather
than omitted). Assigning one distinct `product_id` per `(stationparameter_name,
ts_shortname)` satisfies `STATION_PRODUCT_CATALOG_SCHEMA`'s unique key
`(provider_id, station_id, product_id)` across multi-sensor stations (e.g.,
`V414`) while preserving exact per-sensor published record bounds:

- **Discharge (`Q.U`, `m³/s`, `2` products):** `50` rows (`42` `available`, `8` `unavailable`):
  - `Cmd_U_FULL_STATION`: `44` rows (`36` available, `8` unavailable: `V263`,
    `V41`, `V412`, `V413`, `V414`, `V431`, `V581`, `V669`).
  - `Cmd_U_FULL_SITE`: `6` rows (`6` available: `vhm19`, `vhm60`, `vhm150`,
    `vhm162`, `vhm218`, `vhm235`).
- **Stage (`59` stations, `8` products, `108` rows: `105` `available`, `3` `unavailable`),
  keeping compiled `W.U` (`m`) and raw sensor `W/Cmd_L_*` (`cm`) strictly
  separate:**
  - `W.U` / `Cmd_U_FULL_STATION` (`m`, `1` product): `55` rows (`52` available,
    `3` unavailable: `V414`, `V626`, `V633`).
  - `W` / `Cmd_L_*` (`cm`, `7` products): `53` rows across `44` stations (`53`
    available: `35` `Cmd_L_SK`, `5` `Cmd_L_LB_S`, `4` `Cmd_L_RD`, `4`
    `Cmd_L_BR_S`, `3` `Cmd_L_SK2`, `1` `Cmd_L_LB_S1`, `1` `Cmd_L_LB_S2`).
- **Water temperature (`TWater` / `Cmd_L`, `°C`, `1` product):** `40` rows (`40`
  available, `0` unavailable).

Exact internal `product_id` string spellings across those `11` products,
`native.parquet` column layout, and Step 2 `CatalogueOnly()` placeholder
representation of unestablished Step 3 physical facts (`frequency`,
`statistic`, `temporal_support`, `time_zone`,
`vertical_reference`/`vertical_datum`, `SourceSeries.variant` refinements, and
`qualities.parquet` `AnnotationSchema`) remain open to Step 2 implementation
following current `main` contracts (e.g., `dk_vanda` and `ie_opw`). Do **not**
invent unverified temporal support, frequency, timezone, or datum facts in Step
2 — keep them honestly `unknown` / unresolved until Step 3
([#1390](https://github.com/RivRetrieve/RivRetrieve/issues/1390)) establishes
them from genuine observation evidence.

## Registration, packaged artifacts, and provenance

- **Provider package & registration (`port/is-imo`):**
  - Add `src/rivretrieve/_internal/providers/is_imo/{__init__.py,origins.py,generate_catalogue.py,declaration.py}`
    registering `is_imo` with `observations=CatalogueOnly()`,
    `required_credentials=()`, `optional_credentials=()`, and the conservative
    working baseline `PublisherServicePolicy` in `service_policies`
    (`host_origins=("https://vedurstofa.wiskiweb.kisters.cloud",)`, `1.0 s`
    minimum interval, `max_in_flight=1`, noting no published numeric rate
    limit, refined in Step 4 if needed) so `rr.policy("is_imo")`,
    `docs/request-policies.md`, and shared reference/documentation contracts
    stay aligned from Step 2 onward.
  - Enroll `is_imo` in `BUILTIN_PROVIDER_IDS`
    (`src/rivretrieve/_internal/provider_manifest.py`),
    `ORIGIN_GATE_ENROLLED_PROVIDERS`
    (`src/rivretrieve/_internal/catalogue_origins.py`), and
    `ACQUISITION_PROVENANCE_ENROLLED_PROVIDERS`
    (`src/rivretrieve/_internal/catalogues/artifact.py`).
  - Commit the complete generated format-v3 catalogue under
    `src/rivretrieve/_internal/providers/is_imo/catalogue/`: `format.json`,
    `provider.json`, `products.parquet`, `stations.parquet`,
    `station_products.parquet`, `source_series.parquet`,
    `physical_facts.parquet`, `series_claims.parquet`,
    `station_metadata.parquet`, `provenance.json`, all five
    `provenance_*.parquet` relation tables, and `croissant.json`.
  - Add a minimal `docs/providers/is_imo.md` placeholder satisfying
    `tests/test_documentation.py` (including the `| Request policy |` summary
    row referencing `` `rr.policy("is_imo")` `` and
    `../request-policies.md#policies-by-provider`), regenerate
    `docs/_generated/reference-tables.md` and `docs/request-policies.md` via
    `scripts/generate_reference.py`, regenerate the provider metadata table in
    `docs/station-metadata.md` via `docs/scripts/metadata_fields.py --write`
    (verifiable with `--check`), and update shared contract tests as needed so
    `uv run pytest --logic-only` passes. Leave the complete user guide for Step
    7 ([#1394](https://github.com/RivRetrieve/RivRetrieve/issues/1394)).
- **Provider terms & verbatim provenance parity:**
  - Populate `ProviderInfoCatalog` for `CatalogueOnly` (`live_stations=False`,
    `live_products=False`, `live_station_products=False`,
    `bulk_observations="none"`, deterministic `catalogue_version`).
  - Follow `docs/maintenance/provider-ports.md` and `verified_source_terms`
    strictly against retained `is-imo-config.body`:
    - Back `provider.json["license"] = "CC BY 4.0"` with a verbatim
      `kind="license"` `SourceStatement`.
    - Back `provider.json["citation"]` with a single verbatim `kind="citation"`
      `SourceStatement` quoting IMO's explicit attribution instruction sentence
      without bracketed placeholders (`"When open data from the Icelandic
      Meteorological Office is used under this licence, the source of the
      information (the Icelandic Meteorological Office), the name of the
      dataset, and the licence terms must always be cited."`), and record the
      parallel Icelandic wording and modification/disclaimer text as verbatim
      `kind="terms"` `SourceStatement` records.
  - Note `V77`'s co-ownership (`Vegagerðin og Veðurstofa Íslands`) transparently
    in the metadata notice / private research record.

## Verification and handoff

Step 2 is complete when all of the following are verified on `port/is-imo` and
`RivRetrieve/verification-evidence` `main`:

1. **Private archive PR merged (`RivRetrieve/verification-evidence` `main`):**
   - Derived `native.parquet` collection published, registered in
     `inventory/collections.json`, validated with `archive validate`, and
     verified byte-identical via independent `archive fetch`.
   - `declarations/is_imo/catalogue.json`, `declarations/station_metadata/review.json`
     entry, private archive bindings/tests, and Step 2 update in
     `research/is-imo-source-access.md` merged cleanly.
2. **Public `port/is-imo` PR merged & certified:**
   - `uv run pytest --logic-only`, `uv run ruff check`, and `uv run ty check src`
     pass on `port/is-imo`, covering offline discovery (`rr.find(provider="is_imo", ...)`),
     catalogue schema/origin/provenance/verbatim-statement parity, station
     metadata (`67` stations, `67/67` `station_name`, `52/67` `water_body_name`
     with `"---"` mapped to null, `drainage_area` and `elevation` withheld,
     `V459`/`V416` excluded, zero `external_web_visible != true` leakage),
     station-product counts (`198` rows: `187` `available`, `11` `unavailable`),
     and documentation checks.
   - Controlled private verification via `verify.py --catalogue-inputs` passes
     on the reviewed public and private revisions, certifying exact
     reproducibility of the packaged catalogue artifacts and station metadata
     review bindings.
3. **Public handoff & tracker:** Post a concise, safe public completion summary
   on [#1389](https://github.com/RivRetrieve/RivRetrieve/issues/1389) (linking
   the merged PRs and stating verified counts and withholdings without leaking
   private paths, bodies, or hidden `external_web_visible != true` rows),
   update `#870`'s status note on `is_imo` to reflect Step 2 complete / ready
   for Step 3 (`#1390`, keeping `- [ ] 🚧` and never ticking `- [x]` until Step
   8 merges into `main`), and close `#1389` upon verified completion. Stop at
   the Step 2 handoff; do not begin Steps 3–7.
