# Sweden: SMHI (HydroObs)

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `se_smhi` |
| Country | Sweden |
| Published by | Swedish Meteorological and Hydrological Institute (SMHI) |
| Read from | Official SMHI Hydrological Observations Open Data REST API (`opendata-download-hydroobs.smhi.se/api/version/1.0/`) |
| Quantities | Discharge (daily, 15-minute, monthly), river water temperature (historical 1946–2003) |
| Stations in the catalogue | 878 river stations across 2,012 station-product pairs (catalogue-only stage; observation retrieval stages are planned in subsequent port steps) |
| Station metadata | Station name, drainage area (`catchmentSize`, km²), plus `catchmentName`, `catchmentNumber`, `owner`, `measuringStations`, and `active`. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("se_smhi")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by SMHI | `Creative commons Erkännande 4.0 SE` (CC BY 4.0 SE); attribute SMHI and indicate changes |
| Agency documentation | [SMHI HydroObs Open Data](https://opendata.smhi.se/hydroobs/), [SMHI station resource docs](https://opendata.smhi.se/hydroobs/resources/station), [SMHI data terms](https://www.smhi.se/data/om-smhis-data/villkor-for-anvandning), [SMHI data policy](https://www.smhi.se/data/om-smhis-data/smhis-datapolicy) |

## Offline station discovery and metadata

`se_smhi` currently ships a packaged Format v4 station catalogue supporting
offline discovery (`rr.find`, `rr.metadata`, `rr.metadata_fields`) without
contacting SMHI. Live observation retrieval stages will be added in subsequent
port steps.

- **Scope:** Includes in-scope river parameters `1` (`discharge_daily`), `2`
  (`discharge_15min`), `10` (`discharge_monthly`), and `4`
  (`water_temperature`, historical 1946–2003). Parameter `3` (*Vattenstånd*,
  10 large lakes) and snow/ice parameters `5`–`9` are excluded.
- **Coordinates and CRS:** All four in-scope SMHI INSPIRE/ISO 19139 metadata
  records declare `EPSG:4326`. Six inactive stations carry `(0.0, 0.0)`
  sentinels in SMHI's parameter JSON where SMHI's CSV headers emit blank
  coordinates; these are masked to `null` so all 878 stations remain
  discoverable without false coordinates.
- **Drainage area and extras:** `catchmentSize` maps to `drainage_area_km2`
  with source unit `km2`; upstream sentinels (`-9999.0` on 203 stations and
  `0.0` on station `90050`) are masked to `null`. `catchmentName` is Sweden's
  main river basin (*huvudavrinningsområde*), not necessarily the local river
  at the gauge (`water_body_name` remains unmapped), and gauge elevation is not
  published (`elevation_m` remains unmapped). Empty `catchmentName` strings are
  normalized to `null`; `owner="-"` is preserved verbatim on the 176 historical
  water-temperature stations where SMHI publishes no owner name.
- **Terms and attribution:** Published under `Creative commons Erkännande 4.0 SE`
  (CC BY 4.0 SE). Attribute SMHI as the source and indicate if changes were
  made. SMHI's usage terms advise avoiding unnecessary service load and
  repeated downloads of the same data.
