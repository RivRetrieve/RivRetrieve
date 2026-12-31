# Belgium (Flanders): Waterinfo HIC (`be_hic`) source, scope and access

Complete [Effort #1717](https://github.com/RivRetrieve/RivRetrieve/issues/1717) with an evidence-backed source-and-access handoff for the Belgian Flanders navigable-waterways provider (**HIC**, `be_hic`). This Effort settles scope, publisher terms and attribution, KiWIS route semantics, and bounded live access verification ahead of implementation; publishing this vision alone does not implement the provider.

The port belongs to [RivRetrieve#349](https://github.com/RivRetrieve/RivRetrieve/issues/349) (tracked under [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870); split from Flanders unnavigable waterways `be_vmm` [#1706](https://github.com/RivRetrieve/RivRetrieve/issues/1706)). Follow [provider-port step 1](../../docs/maintenance/provider-ports.md#1-source-scope-and-access) and the [evidence process](../../docs/maintenance/evidence.md). Keep all provider port work on the dedicated `port/be-hic` branch until the full port is complete and approved in final review [#1724](https://github.com/RivRetrieve/RivRetrieve/issues/1724).

## Settled scope

Publish `be_hic` as a single unauthenticated `LiveStages` provider (`required_credentials=()`, `optional_credentials=()`, `countries=("BEL", "NLD")`) covering **Hydrologisch InformatieCentrum (HIC)** — part of **Flanders Hydraulics Research (*Waterbouwkundig Laboratorium*)**, Department of Mobility and Public Works (MOW) — over its public KISTERS **KiWIS `queryServices`** API (`https://hicws.vlaanderen.be/KiWIS/KiWIS?service=kisters&type=queryServices&datasource=4&format=json`):

1. **Official public hydrological product ladder (Table 2 of HIC's webservices manual v28/10/2026; `0` collisions, `0` empty-coverage series):**
   - **Discharge (`Q`, `m³/s` -> `m3/s`):**
     - Daily mean (`DagGem`, `P1D`, `aggmean`): `60` stations (`156169` `50` union `260592` `11` *Calculated discharges at important locations waterways*, deduplicated on `zes29f-1066` `ts_id=83735010`; exposed in one daily discharge product without a separate `calculated` variant, matching `de_bw`'s `(Add.)` precedent while preserving `calc/` in `station_name`).
     - Hourly mean (`60Gem`, `PT1H`, `aggmean`): `49` stations (`156171`).
     - High resolution (`Pv`, `cmdflow.runoff`, 5-min verified): `50` stations (`156170`: `49` `Q` + `1` weir-derived `Q_uitHstuwen` on `OW023-STRUC-1073`).
   - **Water level / stage (all `0 m TAW`, `vertical_reference="above_sea_level"`, `vertical_datum="TAW"`, `m` -> `m`):**
     - Non-tidal navigable waterways (`H`): daily mean (`156162` `DagGem`, `192` stations), hourly mean (`156164` `60Gem`, `192` stations), and high resolution (`156163` `Pv`, `192` stations).
     - Inland tidal river gauges (`W`, `0` coastal buoys — Zeeschelde, Dijle, Durme, Nete, Rupel, Zenne; disjoint from the `192` `H` stations): 10-minute high resolution (`156163` `Pv.10`, `34` stations) and tidal extremes (`156165` `Pv.HWLW`, `510205` `Pv.HW`, `510207` `Pv.LW`, `35` stations each, back to `1888`; exact `PhysicalFacts` and `Tide Number` handling settled in Step 3 `#1719`).
   - **Water temperature (`WT`, `°C` -> `degC`):**
     - High resolution (`156200` `Pv`, 5-min verified): `19` stations (`*-SF-*` stations; internal `ZZ_WVE_WT_All` `505696` excluded per HIC manual guidance).
2. **Timestamps, mixed interval anchoring, quality codes, pacing, and auth:**
   - Query KiWIS with `timezone=UTC` (monotonic across Spring/Autumn DST) on fixed CET `+01:00` day boundaries (`23:00Z`), matching `station_utcoffset="-60"` across `259/259` eligible stations.
   - Empirical Step 1 verification on `dem02a-1066` shows **`60Gem` is `interval_end`** while **`DagGem` is `interval_start`** on CET `+01:00` (to be confirmed across additional stations and `H` in Step 3 `#1719`).
   - Carry KiWIS quality codes (`37` published codes plus `-1`/`255` missing) as observation annotations (schema settled in Step 3 `#1719`).
   - Enforce sequential requests (`max_in_flight=1`) with a conservative inter-request pause (`Manual` §2.2) and chunk high-resolution queries well below the `250,000`-value per-call cap (`Manual` §2.3; e.g., `<= 365 d`).
   - **Authentication (`TYPE 1` vs `TYPE 2/3`):** v1 uses anonymous `TYPE 1` access (`required_credentials=()`). HIC's `TYPE 2/3` OAuth2 Client Credentials Grant (`POST https://hicwsauth.vlaanderen.be/auth`) is documented in the private research record and user docs as a future enhancement once `authentication.py` adds OAuth2 `POST` token exchange (tracked in `#870`).

## Station cohort (`259` gauges) and metadata

From `487` rows returned by `getStationList`, include all **`259` geolocated hydrological gauges** appearing in the `11` official Table 2 hydrological `Cmd` groups (`258` `BEL` + `1` cross-border Dutch RWS Meuse gauge `SINT-WL1-1060` with `country="NLD"`):
- `259/259` carry WGS84 `station_latitude`/`station_longitude` verified to `<= 5e-8°` against `EPSG:3812` (Lambert 2008) and `EPSG:31370` (Lambert 72).
- **`CATCHMENT_SIZE` is 100% placeholder (`'1,00 km²'` on `439/487` rows, blank on `48/487`):** do **not** populate `drainage_area_km2` from `CATCHMENT_SIZE`.
- `station_gauge_datum` (`TAW`) is populated on `100%` of `H`/`W` stations, while live probes on non-zero `station_gauge_datum` stations (`maa08a-1066`, `dem02a-1066`) confirm `Value` is always in `m TAW`.

## Explicit exclusions (documented for future expansion)

- Non-hydrology official Table 2 groups excluded from v1 (group IDs recorded in the private research record for future water-quality/meteo expansion): precipitation (`156166`–`156168`, `156190`, `156191`, `156159`), water quality (`156172` chlorophyll, `156173` conductivity, `421208` salinity, `156197` pH, `156202` turbidity, `156207`/`156208` dissolved oxygen), sediment & velocity (`156188` SSC, `156199` velocity, `156158` flow direction), astronomical tidal predictions (`350099`, `354718`, `512458`, `515316`), and ensemble forecasts (`432821`, `506056`–`506061`).
- Internal non-Table-2 groups (`505696` `ZZ_WVE_WT_All`, etc.) and `228` stations outside the `11` public hydrological groups (including `4` lab/coordinate-less entries).

## Terms and attribution

Published by **Flanders Hydraulics Research — Hydrological Information Centre (HIC)** (`https://hicws.vlaanderen.be/`). HIC grants free consultation and personal download with mandatory acknowledgement (*"Flanders Hydraulics Research. Measurements and forecasts from the database of the Hydrological Information Centre [DATA]. [ date of retrieval : dd/mm/jjjj]."*), reserves intellectual property rights, and states non-commercial/informative intent on the English notice. Accordingly (matching `be_wal`):
- `be_hic` provides **`LiveStages` on-demand retrieval only** (never mirroring observation archives), sets `ProviderInfoCatalog.license = None`, populates `terms` and `citation` verbatim from retained recordings, and sets **`STATION_METADATA_NOTICE`** excluding packaged station metadata from RivRetrieve's MIT software licence.

## Retained verification evidence

Step 1 witnesses are published in private archive collection **`be_hic-access-2026-12-30-v1`** (`release_id: 504209399`, `manifest.sha256: 0ff8f80605f4366a3ef534676bb1203e9efb0d3b387a7fb1971c39b67086908e`, `48` acquisitions / `96` members verified byte-identical after independent `archive fetch`) and summarized in `verification-evidence/research/be-hic-source-access.md`.

## Downstream efforts

- [#1718](https://github.com/RivRetrieve/RivRetrieve/issues/1718) (**Step 2**): Offline `CatalogueBuildPlugin`, `259`-station Format v4 catalogue, `declarations/be_hic/station_metadata.json`, and verbatim `provider.json` provenance.
- [#1719](https://github.com/RivRetrieve/RivRetrieve/issues/1719) (**Step 3**): `PhysicalFacts` across all products, multi-station `DagGem` (`interval_start`) vs `60Gem` (`interval_end`) verification, `cmdtide` semantics, and quality-code / `Tide Number` annotation schemas.
- [#1720](https://github.com/RivRetrieve/RivRetrieve/issues/1720) – [#1723](https://github.com/RivRetrieve/RivRetrieve/issues/1723) (**Steps 4–7**): Retrieval planner/parser, `LiveStages` integration, GRDC-Caravan & deep-reach verification, and `docs/providers/be_hic.md` user documentation.
- [#1724](https://github.com/RivRetrieve/RivRetrieve/issues/1724) (**Step 8**): Final alignment with `main` and manual collaborator review.
