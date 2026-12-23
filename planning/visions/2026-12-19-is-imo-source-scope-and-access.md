# Iceland: Icelandic Meteorological Office (Veðurstofa Íslands, `is_imo`) — source, scope and access

Establish Step 1 of the `is_imo` provider port: who measures and publishes
Iceland's national river hydrometric data, which stations and observation
products RivRetrieve will cover in v1, which programmatic routes are permitted
and reachable, how IMO's static Zarr v2 chunks will be decoded without adding
new runtime dependencies, and under what licence and attribution terms. Later
Efforts build the station catalogue, series semantics, retrieval behavior,
provider integration, verification, and user documentation on this boundary.

Verified completion of the Step 1 work below completes
[#1388](https://github.com/RivRetrieve/RivRetrieve/issues/1388), Step 1 of
[Program #1299](https://github.com/RivRetrieve/RivRetrieve/issues/1299)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access)
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/is-imo` as the base branch for all
PRs in Steps 1–7 (**never `main`**). Step 1 itself makes **no provider code or
catalogue changes in `RivRetrieve/RivRetrieve`**; its deliverables are the
verified Step 1 originals and initial continuing private research record in
`RivRetrieve/verification-evidence`, the safe public handoff summary on
`#1388`, and keeping tracker `#870` current (marked `- [ ] 🚧` when Step 1
execution starts). Exploratory notes in `#1299` (2026-12-16) are leads to
re-verify against genuine retained responses, not adopted authority.

## Source and access

- **Publisher, owners, and network:** Icelandic Meteorological Office
  (*Veðurstofa Íslands*, IMO), publishing Iceland's public surface-water gauge
  network through its KISTERS WISKI Web X static web portal at
  `https://vedurstofa.wiskiweb.kisters.cloud/` (hosted on Amazon S3 behind
  CloudFront, with data files served under
  `https://vedurstofa.wiskiweb.kisters.cloud/internet/`). In the 2026-12-19
  public catalogues, IMO (`Veðurstofa Íslands`) is listed as `owner` for nearly
  all entries, with 1 jointly owned station (`Vegagerðin og Veðurstofa
  Íslands`, co-owned with the Icelandic Road and Coastal Administration) and
  several null-`owner` entries (primarily the 6 `Cmd_U_FULL_SITE` rows); Step 1
  verifies and records the full `owner`/`manager` breakdown in the private
  research record.
- **No hydrology OpenAPI on `api.vedur.is`:** Probing
  `https://api.vedur.is/config.js` on 2026-12-19 confirmed IMO's Swagger portal
  still lists only 8 non-hydrology OpenAPIs (`CAP`, `Dispersion`, `GIS`,
  `EPOS`, `Jöklavefsjá | Glacier`, `Quakes`, `Veður | Weather`, `Volcanoes`).
  WISKI Web X is therefore the sole official programmatic hydrology route.
- **Provider identity and working access kind:** `provider_id` is `is_imo`.
  Adopt anonymous `LiveStages` with `required_credentials=()` and
  `optional_credentials=()` on `ProviderDeclaration` over HTTPS `GET`. Unlike
  `BulkStore` archives, there is no single bulk download file; each
  station-series is an independent static Zarr v2 chunk store ranging from
  ~3 MB across 2 chunks (typical discharge station) up to ~100 MB across 35
  chunks (~8.5 million rows for high-frequency raw sensor stage), making
  on-demand chunk fetching and pruning a natural fit for `LiveStages`.
- **Route structure and `robots.txt` (probed 2026-12-19; retain and verify in
  Step 1):**
  - Portal configuration:
    `https://vedurstofa.wiskiweb.kisters.cloud/config/config.json` (declares
    the data root, filter files, per-view `external_web_visible == true`
    filter, and verbatim English/Icelandic Terms of Use).
  - Station/series filter catalogues:
    `https://vedurstofa.wiskiweb.kisters.cloud/internet/filters/surface_water_{discharge,level,temperature}.parquet`.
  - Quality lookup table:
    `https://vedurstofa.wiskiweb.kisters.cloud/internet/metadata/w7/qualities.parquet`
    (12 quality codes).
  - Time-series Zarr v2 stores:
    `https://vedurstofa.wiskiweb.kisters.cloud/internet/timeseries/{ts_path}/`
    with `time/.zarray`, `data/.zarray`, `time/{chunk}`, and `data/{chunk}.0`.
  - `https://vedurstofa.wiskiweb.kisters.cloud/robots.txt` returned `HTTP 200`
    serving the SPA `index.html` fallback (`x-cache: Error from cloudfront`),
    confirming no `robots.txt` disallow rules exist on the host.
- **Request pacing and published limits:** No numeric rate limit is published.
  Use RivRetrieve's conservative shared default (`DEFAULT_SERVICE_POLICY`:
  `1.0 s` minimum interval, serial `max_in_flight=1`) for Step 1 probes and as
  the working baseline for `PublisherServicePolicy` (`service_policies`) until
  Step 4 establishes final operational pacing.
- **Mandatory public visibility guardrail:** Every public surface-water view in
  `config/config.json` filters `external_web_visible == true` (excluding 58
  hidden discharge rows and 76 hidden level rows in the 2026-12-19 catalogues).
  While Step 1 archives the **unmodified raw publisher `.parquet` files**
  privately in `RivRetrieve/verification-evidence` (required for digest-bound
  provenance), RivRetrieve must strictly enforce `external_web_visible == true`
  everywhere downstream — never probing or fetching hidden series' Zarr stores,
  and never exposing hidden station IDs or metadata in RivRetrieve catalogues,
  code, documentation, or the public `#1388` handoff.

## Settled product scope and exclusions

### In-scope v1 observation products (`external_web_visible == true` only)

Live checks on 2026-12-19 found **69 unique public `station_no` entries**
across the three `surface_water_*` catalogues (100% with native `EPSG:4326`
latitude/longitude and 0 coordinate nulls; final count pending Step 2
`vhm*`/`V*` site-vs-station resolution and river-vs-lake/lagoon verification,
as the surface-water catalogues include non-river water-body leads such as
`V459` *Kleifarvatn* and `V416` *Jökulsárlón II*). Scope v1 to all three
surface-water quantities below; formal physical meaning, unit conversions,
series/variant naming, temporal support, and annotation schemas are established
independently in Step 3
([#1390](https://github.com/RivRetrieve/RivRetrieve/issues/1390)):

1. **Discharge (`surface_water_discharge.parquet`, `Q.U`, `m³/s`):** 50 public
   rows (42 with non-null `ts_first_timestamp` spanning `1932-09-01` to
   `2026-12-19` in the source timestamps; 8 currently empty `shape=[0]` Zarr
   stores). Includes both:
   - Station-level compiled discharge (`Cmd_U_FULL_STATION`, 44 public rows /
     36 with data).
   - Site-level compiled discharge (`Cmd_U_FULL_SITE`, 6 multi-decade series
     `vhm60`, `vhm162`, `vhm19`, `vhm150`, `vhm235`, `vhm218`, all with data
     starting `1956–1985`).
2. **Stage (`surface_water_level.parquet`, 61 unique stations, 111 public rows
   / 108 with data):** By settled maintainer scope, include **both** published
   stage tiers and keep them **strictly separate** as distinct series (never
   silently merged):
   - Compiled full-station stage (`W.U` / `Cmd_U_FULL_STATION`, `m`; 57 public
     rows / 54 with data, `1932–2026`, including 1 `U.FULL.STATION_20_6_mm_ar`
     series).
   - Individual raw logger/sensor stage (`W` / `Cmd_L_*`, `cm`; 54 public rows
     across 45 stations, including 7 stations with no `W.U` data: `V414`,
     `V431`, `V624`, `V626`, `V633`, `V638`, `V669`; Icelandic sensor series
     names include `L.Skynjari`, `L.Loftbola.Skynjari`, `L.Radar`,
     `L.Brunnur.Skynjari`, and `L.BGS-SDI`). Live value comparisons show sensor
     offsets can differ from `W.U` (e.g., `V263`: `3.91 m` vs. `197.3 cm`),
     reinforcing strict separation.
3. **Water temperature (`surface_water_temperature.parquet`, `TWater` /
   `Cmd_L`, `°C`):** 41 public stations, all 41 with data (`1998–2026`).
4. **Quality lookup (`internet/metadata/w7/qualities.parquet`):** 12 quality
   codes (`0` Excellent, `1` `-`, `39`/`40`/`41` Good, `80` Fair, `99` Est
   High, `100` Estimated, `101` Est Low, `120` Suspect, `200` Unchecked, `254`
   errorValue), preserved as source metadata for `AnnotationSchema` in Step 3.

### Explicit exclusions (out of scope for v1)

Exclude all non-river or non-core views published on the same WISKI Web X
portal:

- Sea water (`sea_water_*`: sea level, sea temperature, wind).
- Groundwater (`ground_water_*`: groundwater level and temperature).
- Surface-water electrical conductivity (`surface_water_cond.parquet`).
- Surface-water air temperature (`surface_water_temperature_air` portal view).
- Discharge alarm/threshold definitions (`surface_water_discharge_thres.parquet`).
- Any station or series with `external_web_visible != true`.

## Blosc-LZ4 chunk decoding policy

`pyproject.toml` on `main` does not include `blosc`, `blosc2`, `lz4`, or
`zarr`, and RivRetrieve does not use per-provider optional extras (every
provider works out of the box with a standard install). Note also that `#1299`
compares `is_imo` to `ie_opw`; on `main`, `ie_opw` reads static JSON + `.zip`
CSVs, so `is_imo` is RivRetrieve's first static Parquet + Zarr v2 provider.

Live-probing 13 distinct series types across discharge (`Cmd_U_FULL_STATION`,
`Cmd_U_FULL_SITE`), stage (`W.U` and every `W/Cmd_L_*` shortname), water
temperature (`TWater/Cmd_L`), and empty `shape=[0]` stores on 2026-12-19
confirmed **13/13** share the exact same Zarr v2 schema and compressor:

- `time/.zarray`: `dtype="<i8"` (observed Unix epoch seconds encoding; formal
  timezone, anchor, and historical pre-1968 offset semantics verified in Step
  3), `chunks=[250000]`,
  `compressor={"id": "blosc", "cname": "lz4", "clevel": 5, "shuffle": 1, "blocksize": 0}`.
- `data/.zarray`: `dtype="<f8"` (`[value, quality_key]`), `chunks=[250000, 2]`,
  identical compressor.

**Settled policy:** Reuse RivRetrieve's existing core dependency **`pyarrow`**
(`pyarrow.decompress(..., codec="lz4_raw")`) with a small, well-tested internal
Blosc1 framing and byte-unshuffle helper (**zero new runtime dependencies in
`pyproject.toml`**). End-to-end tests on live chunks (`V198` discharge and
`V414` stage) decoded 2–4 MB chunks in ~2–4 ms and matched catalogue timestamps
to the exact second. Keep this helper behind a clean internal seam and fail
loudly with a clear error if an unsupported Blosc codec, version, or flag is
ever encountered, so switching to `blosc2` in the future remains a localized
internal change with zero public API or catalogue impact.

## Terms, licence, and attribution

Verbatim terms verified in `config/config.json` (`views[4]`, `pathSegment: "information"`, English and Icelandic):

- **Licence:** Creative Commons Attribution 4.0 International (**`CC BY 4.0`**,
  `https://creativecommons.org/licenses/by/4.0/`), in accordance with
  **Icelandic Act No. 45/2018** on the re-use of public sector information
  (`https://www.althingi.is/lagas/nuna/2018045.html`).
- **Attribution requirement (verbatim English):** *"When open data from the
  Icelandic Meteorological Office is used under this licence, the source of the
  information (the Icelandic Meteorological Office), the name of the dataset, and
  the licence terms must always be cited. It must be clearly stated who is
  responsible for processing the information when it is made available to
  others. Example citation: [Dataset name] from the Icelandic Meteorological
  Office. Published under CC BY 4.0."* And when modified: *"The data has been
  modified by [user's name]. The Icelandic Meteorological Office bears no
  responsibility for that processing or interpretation."*
- **Liability disclaimer:** IMO disclaims warranty of suitability, continuous
  availability, and direct/indirect damages to the fullest extent permitted by
  law (noting Icelandic Act No. 25/1991 on product liability).
- **Verbatim parity for provenance (`SourceStatement`):** Step 1's private
  research record must capture the **raw verbatim substrings** (both original
  Icelandic and publisher-provided English, preserving exact JSON string text
  without paraphrasing) directly from the retained `config/config.json` bytes
  rather than copying the formatted summary above, so Step 2
  `verified_public_recording` `exact_text` origin-certification checks pass
  cleanly.
- **Agency correspondence policy:** Terms and attribution are explicit and
  unambiguous; no external agency correspondence is required for Step 1. Do not
  send external correspondence without explicit maintainer authorization.

## Known material unknowns carried forward

Record each material unknown in the private research record together with the
implementation or user claim it affects, without guessing in Step 1:

- **Site-level (`Cmd_U_FULL_SITE`, `vhm*`) vs. station-level (`V*`) identity,
  non-river water bodies, and empty `shape=[0]` series:** Affects Step 2
  ([#1389](https://github.com/RivRetrieve/RivRetrieve/issues/1389)) station
  catalogue identity, deduplication/linking against `site_no` (e.g., `vhm19`
  appears alongside `V449` in discharge and level), whether lake/lagoon entries
  in `surface_water_*` (such as `V459` *Kleifarvatn* and `V416` *Jökulsárlón
  II*) are excluded or retained with honest scope notes, and whether empty
  `shape=[0]` series are listed in `station_products`.
- **Series variants, mixed cadences, timezone semantics, and
  `U.FULL.STATION_20_6_mm_ar`:** Affects Step 3
  ([#1390](https://github.com/RivRetrieve/RivRetrieve/issues/1390))
  `SourceSeries.variant` naming for `W.U` vs. `W/Cmd_L_*` and
  `Cmd_U_FULL_STATION` vs. `Cmd_U_FULL_SITE`, representation of mixed cadences
  (`86400s` / `3600s` / `300s`) and temporal support/statistic, formal timezone
  and historical pre-1968 offset semantics for `<i8` epoch timestamps, meaning
  of the single `U.FULL.STATION_20_6_mm_ar` stage series, vertical
  datum/reference for stage, missing-value encoding, and `AnnotationSchema`
  definitions for `qualities.parquet`.
- **Chunk pruning, multi-chunk latency, and failure semantics:** Affects Step 4
  ([#1391](https://github.com/RivRetrieve/RivRetrieve/issues/1391)) request
  planning for large multi-chunk stores (up to ~35 chunks), exact
  `PublisherServicePolicy` pacing, empty-store (`shape=[0]`) vs. missing-chunk
  (`HTTP 404`) handling, and verifying whether all scoped series (not just the
  13 representative types) share identical Blosc1-LZ4 metadata.

## Downstream boundaries (out of scope for Step 1)

- **Step 2 ([#1389](https://github.com/RivRetrieve/RivRetrieve/issues/1389)):**
  Station catalogue builder, `external_web_visible == true` enforcement,
  `vhm*` site vs. `V*` station identity, descriptive metadata (`river`,
  `catchment_size`, `station_elevation`), and approved packaged artifacts.
- **Step 3 ([#1390](https://github.com/RivRetrieve/RivRetrieve/issues/1390)):**
  `SourceIdentity`, `PhysicalFacts`, strict separation of `W.U` (`m`) and
  `W/Cmd_L_*` (`cm`), mixed-cadence semantics, and `AnnotationSchema` for
  `qualities.parquet`.
- **Step 4 ([#1391](https://github.com/RivRetrieve/RivRetrieve/issues/1391)):**
  Static Zarr v2 chunk addressing/window pruning, Blosc1-LZ4 error/edge cases,
  and operational request pacing.
- **Steps 5–8 ([#1392](https://github.com/RivRetrieve/RivRetrieve/issues/1392)–[#1395](https://github.com/RivRetrieve/RivRetrieve/issues/1395)):**
  Provider integration (including the internal `pyarrow`-backed Blosc1-LZ4
  helper) on `port/is-imo`, verification (including evaluating `LamaH-Ice`
  and/or `E-STREAMS` as bounded observational comparison leads and checking
  earliest-available `1932` reach), user documentation
  (`docs/providers/is_imo.md`), and Step 8 manual review by Thiago Nascimento
  before merging `port/is-imo` into `main` and ticking `#870`.

## Evidence, verification, and handoff

No `is_imo` record exists yet in the private
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
repository. Follow `verification-evidence`'s own branch and archive-intake
conventions during Step 1:

1. **Mark Step 1 in progress on tracker `#870` when execution starts:** Fetch
   the latest body of [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
   immediately before editing and change only `is_imo`'s line from `- [ ]` to
   `- [ ] 🚧`, appending a short status note naming `port/is-imo` and `#1388`
   per [provider-ports.md](../../docs/maintenance/provider-ports.md#keep-the-provider-ports-tracker-current).
2. **Acquire and archive genuine Step 1 originals:** Capture and intake
   manifest-bound originals with receipts covering:
   - `https://vedurstofa.wiskiweb.kisters.cloud/robots.txt` response (SPA
     fallback witness confirming no `robots.txt` disallow rules);
   - `https://vedurstofa.wiskiweb.kisters.cloud/config/config.json` (verbatim
     English/Icelandic `CC BY 4.0` / Act No. 45/2018 terms, data root, view
     definitions, and `external_web_visible == true` filter);
   - `https://api.vedur.is/config.js` (confirming 8 non-hydrology OpenAPIs);
   - unmodified raw filter catalogues
     `internet/filters/surface_water_{discharge,level,temperature}.parquet`
     (archived privately for provenance; filter `external_web_visible == true`
     before inspecting or publishing any station details) and
     `internet/metadata/w7/qualities.parquet`;
   - representative `.zarray` metadata witnesses across all scoped series types
     (including `Cmd_U_FULL_STATION`, `Cmd_U_FULL_SITE`, `W.U`, `W/Cmd_L_*`,
     `TWater/Cmd_L`, and at least one empty `shape=[0]` store such as `V669`
     `Q.U`), plus small genuine Zarr chunk witnesses covering all three scoped
     products (discharge, both `W.U` and `W/Cmd_L_*` stage, and `TWater/Cmd_L`
     water temperature), verified via an ephemeral `pyarrow`-backed Blosc1-LZ4
     decode check recorded in `verification-evidence` (without committing
     decoder code to `RivRetrieve/RivRetrieve` in Step 1).
3. **Create the single continuing private research record:** Author the
   continuing provider research record in `RivRetrieve/verification-evidence`
   following its `<provider>-source-access.md` naming convention (e.g.,
   `research/is-imo-source-access.md`), strictly scoped to Step 1 (verified
   publisher, `owner`/`manager` breakdown, and access facts, `robots.txt`,
   `api.vedur.is` check, settled scope and exclusions, `external_web_visible ==
   true` guardrail, raw verbatim Icelandic and English `CC BY 4.0` / Act No.
   45/2018 excerpts, `.zarray` codec evidence and zero-dependency `pyarrow`
   decoding stance, dated live checks, reconciliations against `#1299`, and
   material unknowns with downstream impacts). Later Efforts extend this same
   file rather than creating parallel records.
4. **Public handoff:** Once the retained Step 1 originals and continuing private
   research record substantiate every claim above, post a concise, safe public
   handoff summary on
   [#1388](https://github.com/RivRetrieve/RivRetrieve/issues/1388) (keeping
   private originals and hidden `external_web_visible != true` rows out of
   public issues and this repository), close `#1388` upon verified completion,
   and keep `#870` marked `- [ ] 🚧` (never ticking `- [x]` until Step 8 merges
   `port/is-imo` into `main`).

Step 1 is complete when the manifest-bound Step 1 originals and continuing
private research record in `RivRetrieve/verification-evidence` substantiate every
source, access, terms, and scope claim above, `#870` is current, and the safe
public handoff summary is posted on `#1388`. Stop at the Step 1 handoff; do not
begin Steps 2–7.
