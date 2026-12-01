# Netherlands Rijkswaterstaat (`nl_rws`) — ad-hoc river-only catalogue filter

Verified completion of this vision completes [#1179](https://github.com/RivRetrieve/RivRetrieve/issues/1179); publishing this vision alone does not.

## Outcome and why it matters

The packaged `nl_rws` catalogue on `main` (`d3bd194e`, 1,706 `Compartiment = "OW"` stations across 10 products) includes non-river locations alongside Dutch rivers and canals: North Sea offshore platforms and `*km uit de kust` marine transects, 3 Caribbean stations on Bonaire, coastal/Wadden Sea/outer-estuary tidal gauges, inland lakes and impounded coastal basins, and recreational bathing beaches and triathlon swim-course temperature stations.

This vision authorizes a targeted, ad-hoc pre-release filter for **`nl_rws` only** so the upcoming RivRetrieve release exposes river-related gauges in `nl_rws`, drops the now-empty `stage_msl_nvt` product, completes the full provenance rebuild across `RivRetrieve/verification-evidence` and `RivRetrieve`, and updates `nl_rws` documentation and tests. Defining a consistent cross-provider station-scope policy across all 28 providers is explicitly deferred to a separate follow-up discussion.

## Settled decisions

### Station inclusion and exclusion boundary

Filter `nl_rws` so only river-related gauges are packaged in the catalogue:

- **Keep:**
  - Inland rivers and streams (including smaller brooks and watercourses).
  - **Tidally influenced inland river reaches** (e.g., lower Rhine, Waal, Lek, Meuse, Nieuwe Maas — actual river channels even where stage is tidally modulated).
  - **Canals, locks, weirs, and pumping stations** connected to the managed flowing-water network (preserving the canal/lock discharge network such as `wilhelminakanaal.*`, `weesp.amsterdamrijnkanaal`, `maastricht.borgharen.julianakanaal`, `oosterhout.sluis1.*`).
- **Exclude:**
  - **Offshore / open-sea North Sea stations:** platforms, windparks, light islands, `*km uit de kust` marine transects, and offshore buoys.
  - **Caribbean Netherlands stations:** the 3 Bonaire coastal gauges (`hato.kayatilburg`, `hato.marinakralendijk`, `kralendijk.plazabeachterminal`).
  - **Coastal, Wadden Sea, and marine / outer-estuary tidal gauges:** North Sea coast, Wadden Sea, Ems-Dollard, Oosterschelde, Westerschelde, and coastal sea-inlet harbours (e.g., Scheveningen, Den Helder/Marsdiep, Delfzijl, Harlingen, Vlissingen).
  - **Inland lakes and impounded coastal basins:** IJsselmeer, Markermeer, IJmeer, Randmeren (Veluwemeer, Ketelmeer, Vossemeer, Gooimeer, Eemmeer, Wolderwijd, Nijkerkernauw, Zwarte Meer, etc.), Grevelingenmeer, Veerse Meer, Haringvliet, Volkerak/Zoommeer, Lauwersmeer, and similar standing basins.
  - **Recreational bathing beaches and triathlon swim courses:** recreation points (predominantly water-temperature-only) such as `badstrand`, `zwemstrand`, `triathlon`, and locations marked `strand` in `Naam` or `Omschrijving`.

### Product scope (`stage_msl_nvt` removed)

- Remove `stage_msl_nvt` (`OW:WATHTE:cm:MSL:NVT`) from `nl_rws`'s admitted products, reducing the baseline 10 products to 9 (`discharge_m3s_nvt`, `discharge_m3s_gem24h`, `discharge_m3d_nvt`, `stage_nap_nvt`, `stage_nap_gem24h`, `stage_plaatslr_nvt`, `stage_taw_nvt`, `water_temperature_nvt`, `water_temperature_gem24h`), because all 18 `MSL` stations are North Sea/coastal marine locations (platforms, windparks, light island, `ameland.westgat`) or Bonaire (1).
- Do not leave any admitted product in `products.parquet` with zero available stations (see the 5-station `discharge_m3d_nvt` sluice note under repository facts below).

### Full two-repo rebuild and publication

Complete the entire catalogue maintenance process rather than patching parquet files in place:

1. Implement the station and product filtering in `nl_rws` (`station_native_table()` in `src/rivretrieve/_internal/providers/nl_rws/generate_catalogue.py`, and `PRODUCT_DEFINITIONS` in `src/rivretrieve/_internal/providers/nl_rws/series.py`, which `catalogue_series.py` and `config.py` read from).
2. Publish the matching filtered `maintenance/catalogue/nl_rws/official/native.parquet` (and any updated collection/receipt metadata or replacement recorded observation fixtures if needed) in `RivRetrieve/verification-evidence`.
3. Rebuild and verify the packaged catalogue artifacts under `src/rivretrieve/_internal/providers/nl_rws/catalogue/`, update `docs/providers/nl_rws.md` and `docs/_generated/reference-tables.md` (via `scripts/generate_reference.py`), and update unit, catalogue, and recorded-evidence tests.

### Filtering mechanism left open to implementation

The exact filtering mechanism is intentionally not prescribed. The implementing agent may choose the cleanest, auditable, license-clean combination of signals—such as Rijkswaterstaat `OphalenCatalogus` metadata (`Hoedanigheid="MSL"`, wave height `Hm0`/`H1/3`, `Naam`/`Omschrijving` rules, coordinate bounds), permissively licensed/CC0 reference data used during authoring, and/or explicit reviewed station-ID exclusion sets in `generate_catalogue.py` (following the existing pattern in `ie_opw`, `si_arso`, `be_wal`, and `co_ideam`)—provided the final kept/excluded split satisfies the boundary above and is reproducible offline from the retained source snapshot.

## Scope boundaries and constraints

- **`nl_rws` only:** Do not change any other provider's catalogue or introduce a repo-wide station-filtering framework.
- **Preserve runtime contracts:** Keep `nl_rws` observation retrieval, fixed `+01:00` time zone handling, quality annotations, and the `identity.origin = "response"` catalogue-series contract (settled in #1178 / PR #1183) intact, except removing `stage_msl_nvt` (and `discharge_m3d_nvt` only if zero stations remain on it).
- **License cleanliness (MIT / CC0):** RivRetrieve is MIT-licensed and Rijkswaterstaat data is `CC0-1.0`. Do **not** incorporate non-commercial or share-alike external hydrofabric datasets—such as GRIT v1.0 (`CC BY-NC 4.0`), MERIT (`CC BY-NC 4.0` / `CC BY-NC-SA 4.0`), or TDX-Hydro (`CC BY-SA 4.0`)—or outputs derived directly from them into RivRetrieve's packaged catalogue artifacts, provenance, or shipped exclusion rules. Shipped catalogue builds must remain reproducible offline from the retained `01b_catalogus_extended.json` input plus code-authored rules/exclusion sets in `nl_rws/generate_catalogue.py`.
- **Origin-gate and provenance invariants:**
  - `validate_catalogue_origins` (`src/rivretrieve/_internal/catalogue_origins.py`) enforces a strict 1:1 station-ID match between `native_table` and `stations.parquet`.
  - `read_catalogue_sources()` in `src/rivretrieve/_internal/providers/nl_rws/generate_catalogue.py` enforces byte-for-byte equality between the recomputed `station_native_table()` and `maintenance/catalogue/nl_rws/official/native.parquet` in `RivRetrieve/verification-evidence`.
  - Packaged `provenance.json`, `format.json`, and `croissant.json` must pin the final reviewed code and `verification-evidence` revisions cleanly per `docs/maintenance/evidence.md`.
- **Controlled material hygiene:** Keep private archive material and receipts out of public repositories, logs, and distribution packages per `AGENTS.md` and `docs/maintenance/evidence.md`.

## Relevant repository facts and empirical pitfalls

Baseline checked on `main` (`d3bd194e`) against the packaged `nl_rws` catalogue (1,706 stations: 908 water-temperature-only, 428 stage-only, 172 stage + temperature, 198 with discharge) and Rijkswaterstaat's `OphalenCatalogus`:

- **Available `OphalenCatalogus` fields and signals:** `LocatieLijst` publishes `Locatie_MessageID`, `Code`, `Coordinatenstelsel`, `Lat`, `Lon`, `Naam`, and `Omschrijving` (no explicit water-body type column). `Omschrijving` differs from `Naam` at many stations and sometimes labels beaches directly (e.g., `aalst.derietschoof.1` carries `Omschrijving = "strand"`). Outside the admitted products, `AquoMetadataLocatieLijst` also links locations to `ProcesType = "astronomisch"` (114 stations), tidal-extreme groupings `GETETM2`/`GETETMSL2`/`GETETBRKD2` (200 stations; 211 union with `astronomisch`), wave height (`Hm0`/`H1/3`, 111 stations; 0 on inland rivers), and salinity (`SALNTT`, 415 stations).
- **Known pitfalls to avoid:**
  - Do not use RWS `astronomisch` / `GETETM2` links as an unqualified exclusion rule: while they cover ~211 coastal, estuarine, and historical pre-Afsluitdijk Zuiderzee stations, they also include tidally influenced inland lower-river stage stations (e.g., `gorinchem`, `zaltbommel`, `hagestein.beneden`, `lith.beneden`) that belong in the kept set.
  - Coarse global hydrofabric masks/classes misclassify Dutch hydrology: GRWL class `126` ("tidal/delta") flags major freshwater inland river and canal discharge stations (`kampen` / `kampen.ijssel`, `zwolle.ijssel`, `genemuiden`, `zwartsluis.*`, `oosterhout.sluis1.*`, `wilhelminakanaal.sluisi`), and global river networks miss >100 smaller Dutch streams/brooks/canals that publish discharge (e.g., `aa.helmond`, `almen`, `beekendonk.biezenloop`, `blaarthem`).
- **Product and station-count touchpoints:** `src/rivretrieve/_internal/providers/nl_rws/series.py` (`PRODUCT_DEFINITIONS`), `docs/providers/nl_rws.md`, `docs/_generated/reference-tables.md` (via `uv run python scripts/generate_reference.py`), `tests/test_nl_rws_generate_catalogue.py`, `tests/test_nl_rws_integration.py`, `tests/test_nl_rws_retrieval.py`, `tests/test_nl_rws_series.py`, `tests/test_discovery.py`, `tests/test_boundary_probe_harness.py`, `tests/test_package.py`, and `tests/test_nl_rws_recorded.py` (which currently replays `08_obs_wathte_msl_a12_2026_11_meting.json` via `rr.find(station="a12")`).
- **Borderline discharge structures and recorded-evidence fixtures to resolve cleanly:**
  - **All 5 `discharge_m3d_nvt` stations** sit on IJsselmeer/Markermeer/Wadden/Randmeren sluices: `denoever.waddenzee.voorhaven`, `kornwerderzand.waddenzee.buitenhaven`, `krabbersgat.ijsselmeer`, `lelystad.houtribsluis.noord`, and `dronten.roggebotsluis.vossemeer`. Other borderline discharge stations sit on Delta Works or lake-edge structures (`kats.zandkreekdam`, `willemstad.volkeraksluizen.*`, `rilland.bathsespuisluis`, `stavoren.gemaalhoogland.buiten`). Make a clear, consistent, documented call on these boundary sluices; if all 5 `discharge_m3d_nvt` stations are excluded, remove the empty `discharge_m3d_nvt` product cleanly alongside `stage_msl_nvt`.
  - `tests/test_nl_rws_recorded.py` currently exercises `stage_plaatslr_nvt` through `rr.find(station="markermeer.midden", ...)` (an excluded Markermeer lake station, `19_obs_wathte_plaatslr_nonempty_meting.json`) and `discharge_m3d_nvt` through `denoever.waddenzee.voorhaven` (`18_obs_q_m3d_nonempty_meting.json`). Keep genuine-input verification intact for every retained product (for `stage_plaatslr_nvt`, ~15 river/canal stations remain in scope—such as `maaseik`, `malden.maaswaalkanaal.*`, `nieuwegein.doorslag`, `shertogenbosch.poeldonk.aa`—so capture/retain an in-scope genuine recording or update the test without weakening product coverage).

## Evidence of completion

1. `nl_rws` station filtering is implemented in `src/rivretrieve/_internal/providers/nl_rws/generate_catalogue.py` (and `stage_msl_nvt` removed from `PRODUCT_DEFINITIONS` in `src/rivretrieve/_internal/providers/nl_rws/series.py`), with an auditable summary of kept vs. excluded station counts and borderline calls showing offshore North Sea, Bonaire, coastal/Wadden/outer-estuary tidal gauges, inland lakes/impounded basins, and swimming beaches/triathlon sites excluded while inland rivers, tidal lower rivers, and flowing-network canals/locks/weirs/pumps remain included.
2. Every admitted product in `src/rivretrieve/_internal/providers/nl_rws/catalogue/products.parquet` has at least one available station (with `stage_msl_nvt` removed, and `discharge_m3d_nvt` either retained with kept sluice station(s) or cleanly removed if zero stations remain).
3. Matching filtered `maintenance/catalogue/nl_rws/official/native.parquet` (and any updated recorded-evidence assets) is published in `RivRetrieve/verification-evidence`, and all packaged `nl_rws` catalogue artifacts (`stations.parquet`, `station_metadata.parquet`, `station_products.parquet`, `products.parquet`, `source_series.parquet`, `physical_facts.parquet`, `provenance.json`, `format.json`, `croissant.json`, etc.) are rebuilt and repinned to the final code and archive revisions.
4. `docs/providers/nl_rws.md` and `docs/_generated/reference-tables.md` reflect the updated station count, ad-hoc river-only station scope and exclusions, admitted products table, and vertical datums (without `MSL`).
5. Verification passes with no regressions: `uv run ruff check`, `uv run ruff format --check`, `uv run ty check src`, `uv run pytest --logic-only`, and full retained-input verification via `RivRetrieve/verification-evidence`'s coordinator (covering `tests/test_nl_rws_*.py` and catalogue provenance/integrity/packaging suites).
