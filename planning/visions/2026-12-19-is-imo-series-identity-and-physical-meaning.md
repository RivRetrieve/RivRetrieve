# Iceland: Icelandic Meteorological Office (`is_imo`) — series identity and physical meaning

Establish verified source-series identities, physical facts, unit admission
rules, stream variants, and observation-annotation schemas for the Icelandic
Meteorological Office (*Veðurstofa Íslands*, `is_imo`) on `port/is-imo`. Users
can inspect established physical semantics offline via `rr.find`, `rr.pick`,
and `rr.series` (or `rr.as_frame`)—cleanly separating compiled full-station
stage from raw sensor stage streams and station-level from site-level
discharge—and Step 4 observation parsing will share the exact same
`SeriesMapping` and `AnnotationSchema` definitions without collapsing separate
records or guessing unstated temporal or vertical facts.

Verified completion of the Step 3 work below completes
[#1390](https://github.com/RivRetrieve/RivRetrieve/issues/1390), Step 3 of
[Program #1299](https://github.com/RivRetrieve/RivRetrieve/issues/1299)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 3 of the provider-port guide](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), the
completed [Step 1 vision](2026-12-19-is-imo-source-scope-and-access.md)
([#1388](https://github.com/RivRetrieve/RivRetrieve/issues/1388)), and the
completed [Step 2 vision](2026-12-19-is-imo-station-catalogue-and-metadata.md)
([#1389](https://github.com/RivRetrieve/RivRetrieve/issues/1389)).

In `RivRetrieve/RivRetrieve`, target `port/is-imo` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's own `main` branch and archive-intake conventions.

## Established source evidence and private archive scope

Step 3 builds on the retained Step 1 (`is_imo-access-2026-12-19-v1`, release
`489028355`) and Step 2 (`is_imo-catalogue-native-2026-12-19-v1`, release
`489131168`) collections in `RivRetrieve/verification-evidence` (merged at
`c81901d0f3d1a449fc144a6a1c0162c3b1199193`, PR `#250`), plus one small bounded
Step 3 evidence collection capturing the live Zarr metadata and historical
chunks that settle Step 3 semantics:

1. **Reuse already-retained Step 1 captures:**
   - `web/is-imo-config.body`: explicitly declares
     `unify.ts.dataFetch.timezone = "UTC"`, parameter labels (`Q_U`, `W_U`,
     `W`, `TWater`), and `unify.ts.showQuality = true`.
   - `web/is-imo-filter-{discharge,level,temperature}.body`: across all `198`
     public river station-product rows (`67` stations, `external_web_visible ==
     true`, excluding `V459` and `V416`), explicitly publish
     `parametertype_name` (`River Discharge`, `River Stage`, `Temperature`),
     `unit_symbol` (`m³/s`, `m`, `cm`, `°C`), `ts_spacing = null`,
     `ts_aggregations = null`, `ts_value_type = null`, `statistic_labels = []`,
     `station_height_value = null`, mixed `ts_interpolation_type` (`1`, `2`,
     `null`), and exact `ts_first_timestamp`/`ts_last_timestamp` in UTC.
   - `web/is-imo-qualities.body` + `.receipt.json`
     (`internet/metadata/w7/qualities.parquet`, already archived in Step 1):
     authoritative 12-row mapping of integer `quality_key` to English
     `quality_code` and Icelandic `quality_description`. Bind this recording
     into `declarations/is_imo/catalogue.json` for Step 3.
   - Retained Step 1 Zarr chunks (`V198` `Q.U/Cmd_U_FULL_STATION`, `V543`
     `W.U/Cmd_U_FULL_STATION`, `V669` `W/Cmd_L_SK`, `V665` `TWater/Cmd_L`).
2. **Capture and publish one bounded Step 3 collection in `RivRetrieve/verification-evidence`:**
   - Retain Zarr group `.zattrs` across all four series families
     (`vhm10/V10/Q_U/Cmd_U_FULL_STATION/.zattrs`,
     `vhm107/V543/W_U/Cmd_U_FULL_STATION/.zattrs`,
     `VHM669/V669/W/Cmd_L_SK/.zattrs`, `vhm665/V665/TWater/Cmd_L/.zattrs`),
     proving `"columns": ["data", "quality"]` and `"ts_spacing": null`
     (noting that `"aggregations"` entries like `P1D`/`PT1H` have no separate
     published Zarr sub-arrays under `/P1D/` or `/aggregations/P1D/`).
   - Retain pre-1968 station chunk 0 (`vhm10/V10/Q_U/Cmd_U_FULL_STATION`,
     `1932–2009`, `.zarray` + `time/0` + `data/0.0`) proving smooth UTC epoch
     continuity across Iceland's 1968 timezone transition and mixed daily →
     irregular-breakpoint → hourly cadence within one series.
   - Retain site-level discharge chunk 0 (`vhm235/vhm235/Q_U/Cmd_U_FULL_SITE`,
     `1985–2016`, `.zarray` + `time/0` + `data/0.0`) proving `Cmd_U_FULL_SITE`
     structure, mixed cadences, and quality codes (`40`, `41`, `100`, `120`).
   - Register the collection in `inventory/collections.json`, wire it into
     `archive/test_bindings.py`, `declarations/is_imo/catalogue.json`,
     `verification/is_imo/`, and `tests/source/test_is_imo_catalogue.py`, and
     append a Step 3 section to `research/is-imo-source-access.md`.

## Settled Step 3 series contract

### 1. Admitted quantities, native units, and stream variants (all 11 products)

All `11` Step 2 products are admitted with established `quantity`,
`source_unit`, `normalized_unit`, and `Admission` conversion. Confirm and
preserve that `U.FULL.STATION_20_6_mm_ar` (mentioned as an unverified lead in
`#1299`) does not occur in any of the `67` public river stations.

| `product_id` | Native `(stationparameter_name, ts_shortname)` | `quantity` | `source_unit` | `normalized_unit` | Admission target (`factor`) | `SourceSeries.variant` | Public rows (`avail` / `unavail`) |
|---|---|---|---|---|---|---|---|
| `Q_U_FULL_STATION` | `Q.U/Cmd_U_FULL_STATION` | `discharge` | `m³/s` | `m3/s` | `m3/s` (`1.0`) | `station` | `36` / `8` |
| `Q_U_FULL_SITE` | `Q.U/Cmd_U_FULL_SITE` | `discharge` | `m³/s` | `m3/s` | `m3/s` (`1.0`) | `site` | `6` / `0` |
| `W_U_FULL_STATION` | `W.U/Cmd_U_FULL_STATION` | `stage` | `m` | `m` | `m` (`1.0`) | `compiled` | `52` / `3` |
| `W_L_SK` | `W/Cmd_L_SK` | `stage` | `cm` | `cm` | `m` (`0.01`) | `sensor_sk` | `35` / `0` |
| `W_L_SK2` | `W/Cmd_L_SK2` | `stage` | `cm` | `cm` | `m` (`0.01`) | `sensor_sk2` | `3` / `0` |
| `W_L_BR_S` | `W/Cmd_L_BR_S` | `stage` | `cm` | `cm` | `m` (`0.01`) | `sensor_br_s` | `4` / `0` |
| `W_L_LB_S` | `W/Cmd_L_LB_S` | `stage` | `cm` | `cm` | `m` (`0.01`) | `sensor_lb_s` | `5` / `0` |
| `W_L_LB_S1` | `W/Cmd_L_LB_S1` | `stage` | `cm` | `cm` | `m` (`0.01`) | `sensor_lb_s1` | `1` / `0` |
| `W_L_LB_S2` | `W/Cmd_L_LB_S2` | `stage` | `cm` | `cm` | `m` (`0.01`) | `sensor_lb_s2` | `1` / `0` |
| `W_L_RD` | `W/Cmd_L_RD` | `stage` | `cm` | `cm` | `m` (`0.01`) | `sensor_rd` | `4` / `0` |
| `TWATER_L` | `TWater/Cmd_L` | `temperature` | `°C` | `degC` | `degC` (`1.0`) | `None` | `40` / `0` |

- **Strict stream separation:** At `40` shared stations, IMO publishes compiled
  stage (`W.U/Cmd_U_FULL_STATION`, `m`) alongside one to three raw sensor stage
  streams (`W/Cmd_L_*`, `cm`; Icelandic `timeseries_name` labels:
  `L.Skynjari` pressure sensor, `L.Loftbola.Skynjari` air bubbler,
  `L.Brunnur.Skynjari` stilling well, `L.Radar` radar; e.g., `V414` carries
  `W_L_LB_S1`, `W_L_LB_S2`, and `W_L_SK`). Never merge `W.U` and `W/Cmd_L_*`
  or collapse multiple sensors into one stream; `variant` keeps every parallel
  stage stream and both discharge scopes directly selectable via
  `rr.find(..., variant=...)` and `rr.pick(..., variant=...)`.
- **Unit normalization integrity:** `W/Cmd_L_*` streams preserve
  `source_unit="cm"` and `normalized_unit="cm"` on `PhysicalFacts`; conversion
  from `cm` to `m` (`×0.01`) occurs strictly through `Admission`, never by
  mutating `normalized_unit`.

### 2. Temporal and vertical-reference facts

Follow the KISTERS WISKI `be_wal` (`05-*.Complet`) precedent:

- **Established:**
  - `time_zone = "+00:00"` (UTC), backed by `config.json`
    (`unify.ts.dataFetch.timezone = "UTC"`), UTC filter Parquet bounds, and
    strictly monotonic `<i8` Unix epoch seconds verified across `1932–2026`
    (including smooth continuity across Iceland's 1968 timezone transition on
    `V10`).
  - `clipping_axis = ClippingAxis.SOURCE_TIMESTAMP`.
- **Explicitly `not_established` (and `label_time = None`, never guessed or inferred):**
  - `frequency`, `statistic`, `temporal_support`, `day_definition`,
    `timestamp_anchor` (all `EvidenceState.NOT_ESTABLISHED`), and
    `label_time = None`: every IMO Zarr stream mixes cadences
    inside a single series (`V10`: `86400s` daily in 1932 → irregular chart
    breakpoints → `3600s` hourly; `V198`: irregular breakpoints + `3600s`/
    `1800s`/`300s`/`60s`; `V543`: `3600s`/`900s`/`120s`/`60s`; `V669`:
    `3600s`/`60s`; `V665`: `180s`/`120s`/`60s`), `ts_spacing` /
    `ts_aggregations` / `ts_value_type` are `null`, `statistic_labels` is `[]`,
    and `ts_interpolation_type` mixes `1`, `2`, and `null`.
  - `vertical_reference` and `vertical_datum` on all 8 stage products:
    `station_height_value` is `null` on all `67/67` stations, and published
    stage values prove a genuine mix of local staff-gauge zero (`~0.2–3 m`,
    even at `260–360 m` elevation) and sea-level heights (`V41` `51.59 m`,
    `V543` `48.9 m`, `V579` `35.73 m`, `V159` `42.19 m`, `V77` `9.85 m`),
    including a mid-record datum shift on `V89` (*Múlakvísl*) from `30.64 m` to
    `5.12 m` after the 2011 jökulhlaup destroyed the bridge.

### 3. Observation annotations (`AnnotationSchema` for `qualities.parquet`)

Declare an observation-scoped `AnnotationSchema` (`schema_id="is_imo.quality"`,
`provider_id="is_imo"`, `scope=AnnotationScope.OBSERVATION`) in
`annotations.py` covering all 11 products—ready for Step 4/5 parsers to attach
at parse time via `MappedAnnotationColumns` /
`ObservationAnnotationTable.from_measured_rows`—matching `au_bom`'s two-column
pattern:

- **`quality_key` (`Int64`):** verbatim integer quality key from column `1`
  (`"quality"`) of Zarr `data` (`<f8` array storing exact integers; nullable if
  a NaN ever occurs; any unmapped future integer preserved verbatim).
- **`quality_code` (`String`):** verbatim English short label joined from
  official `internet/metadata/w7/qualities.parquet` (`null` if an unmapped
  integer appears). Preserve exact source text from `qualities.parquet`:
  - `0` → `Excellent` (*Quality control data (Excellent)*)
  - `1` → `-` (*-*)
  - `39` → `Good` (*Gott+*)
  - `40` → `Good` (*Rétt gögn*)
  - `41` → `Good` (*Gott-*)
  - `80` → `Fair` (*Gögn sem eru nokkuð rétt (> 95)*)
  - `99` → `Est High` (*Notað fyrir Merger agent hækka forgang*)
  - `100` → `Estimated` (*Áætluð gögn, nánar skýrt með Standard remark*)
  - `101` → `Est Low ` (*Notað fyrir Merger agent, lækka forgang*)
  - `120` → `Suspect` (*Vafasöm gögn, nánar skýrt með standard remark*)
  - `200` → `Unchecked` (*Óyfirfarin gögn*)
  - `254` → `errorValue` (*Villukóði - breyta í hærri value*)
- Document the complete 12-code table (with Icelandic descriptions) in the
  `AnnotationField` descriptions and cite official `https://` IMO URLs
  (`https://vedurstofa.wiskiweb.kisters.cloud/` /
  `https://vedurstofa.wiskiweb.kisters.cloud/internet/metadata/w7/qualities.parquet`).
- **No ranking or filtering:** Never drop, alter, or rank rows by quality code
  (including `254` `errorValue` and `120` `Suspect`), and never create stream
  variants for quality-code transitions.

### 4. Missing-value encoding and error contracts

- **Sparse timestamps:** Across `1,042,332` decoded rows (including `170`
  multi-week gaps on `V198`), IMO omits missing periods rather than padding
  NaN rows (`0` NaN values or NaN quality codes observed). Any future `NaN`/
  `Inf` in `<f8` must be handled explicitly without inventing values.
- **Structural vs. unsupported errors:** Malformed `.zattrs`/`.zarray`/Blosc
  payloads or `HTTP 200` `text/html` CloudFront SPA fallbacks map to
  `UnsupportedSourceStructureError` (`source.unsupported_structure`). Validly
  parsed series with unmapped units or quantities map to
  `OutcomeStatus.UNSUPPORTED`.
- **Blosc1 wire detail verified for Step 3 & Step 4:** IMO Zarr v2 chunks use
  Blosc1-LZ4 with byte-shuffle (`flags=0x21`, `typesize=8`,
  `blocksize=1048576`): full blocks (`blen == blocksize`) are split into
  `typesize` sub-streams and may be written out of order in `bstarts`
  (multithreaded encoder), while the partial trailing block (`blen <
  blocksize`) is a single shuffled LZ4 stream. `pyarrow.Codec("lz4_raw")`
  decodes every chunk cleanly with zero new runtime dependencies.

## Public code, catalogue, and documentation deliverables

1. **Shared series & annotation modules under `src/rivretrieve/_internal/providers/is_imo/`:**
   - Add `annotations.py` defining `IS_IMO_QUALITY_SCHEMA`, the verified 12-code
     lookup table (verified against retained `qualities.parquet` in tests), and
     helpers for building observation annotations (`ObservationAnnotationTable.from_measured_rows` /
     `MappedAnnotationColumns`) for Step 4/5 parsers.
   - Add `series.py` owning `PRODUCT_SPECS` and the 11 `SeriesMapping`
     definitions (`generate_catalogue.py` imports from `series.py`, never vice
     versa, preserving the `MAINTAINER_ROLES` boundary enforced by
     `tests/test_provider_architecture_contracts.py`). Project
     `products.parquet` via shared `product_row(...)` (with `Admission`
     computed dynamically via `admission(facts)`) and build
     `SourceDescriptions` explicitly setting `SourceDescription(...,
     variant=mapping.variant, ...)` (matching `be_wal/series.py`,
     `si_arso/series.py`, and `it_arpae/series.py`, because
     `describe_mapped_products` / `generic_source_descriptions` do not forward
     `variant`).
   - Update `origins.py` (`CATALOGUE_BUILD_DECLARATIONS`, Step 3 temporal/
     series/quality evidence facts, and updated transformation descriptions)
     and `generate_catalogue.py` to bind `is-imo-qualities` plus the Step 3
     evidence captures with an explicit Step 3 capture-kind allowlist, project
     `products.parquet` and `source_series` / `physical_facts` /
     `series_claims` from `series.py`, and remove the unused `tmp_path`
     parameter in `tests/test_is_imo_catalogue.py`.
2. **Re-certify packaged format-v3 catalogue:**
   - Rebuild and commit the updated format-v3 artifacts in
     `src/rivretrieve/_internal/providers/is_imo/catalogue/` (still zero
     `native.parquet`) via controlled `verify.py --catalogue-inputs` pinning
     the merged `RivRetrieve/verification-evidence` `main` commit.
   - Regenerate `docs/_generated/reference-tables.md` (and check
     `docs/request-policies.md` and `docs/station-metadata.md`) and update
     `docs/providers/is_imo.md` with the Step 3 status note.
3. **Tests:**
   - Expand `tests/test_is_imo_catalogue.py` and add focused unit tests for
     `series.py` and `annotations.py` covering all 11 `SeriesMapping`
     definitions, `cm -> m` Admission (`×0.01`), `variant` selection via
     `rr.find` / `rr.pick`, `time_zone="+00:00"`, all `not_established`
     temporal/vertical fields (`label_time=None`), `IS_IMO_QUALITY_SCHEMA`
     schema/code mapping (including unmapped integers → `null` label and
     verbatim `254`/`120` retention), and local structural-validation /
     admission contract checks (`UnsupportedSourceStructureError` for malformed
     series metadata vs. `Admission(status="unsupported")` for unmapped units
     or quantities; live HTML/Blosc chunk error mapping is wired in Step 4/5
     `parse.py`).

## Explicit scope boundaries and exclusions

- **No live observation retrieval yet:** `declaration.py` remains
  `CatalogueOnly()` through Step 3; Zarr chunk fetching, range clipping, and
  `rr.fetch` belong to Steps 4–5 (`#1391`, `#1392`).
- **No public leaks:** Never commit `native.parquet`, raw retained response
  bodies, private filesystem paths, or hidden (`external_web_visible != true`)
  rows into `RivRetrieve/RivRetrieve` or GitHub issues.
- **No unapproved external email:** Any combined email to IMO (covering Step 2's
  `catchment_size` bug + `station_elevation` unit/datum and Step 3's stage
  datums/cadence semantics) remains deferred for explicit maintainer approval
  after Step 3.
- **Tracker `#870` stays `- [ ] 🚧`:** Update only `is_imo`'s status note to
  Step 3 complete / next Step 4 `#1391`; never tick `- [x]` until Step 8
  merges into `main`.

## Evidence of success

Step 3 (`#1390`) is complete only when all of the following are verified on
merged targets:

1. **Private archive (`RivRetrieve/verification-evidence` `main`):** Step 3
   evidence collection published and registered in `inventory/collections.json`,
   `archive validate` and independent `archive fetch` pass, `declarations/is_imo/catalogue.json`,
   `archive/test_bindings.py`, `verification/is_imo/`, `tests/source/test_is_imo_catalogue.py`
   (including independent verification of `qualities.parquet`, `.zattrs`
   columns, pre-1968 UTC continuity, and Step 3 `PhysicalFacts`/`variant`/
   `AnnotationSchema` parity), and `research/is-imo-source-access.md` are
   independently reviewed, pass CI, and merge into `main`.
2. **Public port (`RivRetrieve/RivRetrieve` `port/is-imo`, never `main`):**
   `series.py`, `annotations.py`, updated `generate_catalogue.py`/`origins.py`,
   re-certified format-v3 `catalogue/` pinning the merged private archive `main`
   commit, regenerated docs, and tests pass controlled
   `verify.py --catalogue-inputs`, `pytest --logic-only`, `ruff format --check`,
   `ruff check`, `ty check src`, and `docs/scripts/metadata_fields.py --check`,
   pass independent review and CI, and merge into `port/is-imo`.
3. **Issue & checkout hygiene:** Safe public completion summary posted on
   `#1390`, `#1390` closed (`completed`), `#870` status note updated (keeping
   `- [ ] 🚧`), local `port/is-imo` checkout fast-forwarded cleanly, and merged
   implementation worktrees/branches cleaned up.
