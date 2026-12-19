# United Kingdom (England): Environment Agency Hydrology API

[Documentation index](../README.md) · [Usage](../usage.md)

> **Port in progress (Step 2, catalogue only):** `uk_ea` currently provides the
> offline station catalogue and station metadata (`rr.find`, `rr.metadata`,
> `rr.describe`, `rr.provenance`). Series meaning, observation retrieval and full
> provider documentation will follow on `port/uk-ea`.

| | |
|---|---|
| Provider | `uk_ea` |
| Country | United Kingdom (England) |
| Published by | Environment Agency |
| Read from | Hydrology API (`environment.data.gov.uk/hydrology`) |
| Quantities | Discharge (`discharge`), river level (`stage`) and water temperature (`water_temperature`), as 15-minute and daily series. Only the Environment Agency's "Qualified" series ("qualified and quality checked versions of direct measurements") are included |
| Stations in the catalogue | 2,984 stations listed with at least one discharge, river level or Qualified water temperature series, whether Active, Suspended or Closed (19 December 2026) |
| Availability | Every station-product is `unknown`. The Environment Agency lists the series for the station, but RivRetrieve has not checked that readings exist, and some listed series have none |
| Coordinates | Latitude and longitude as published. The Environment Agency does not state their reference system, so `crs` is `unknown` |
| Station metadata | Station name, water-body name and drainage area (km²); no elevation. A station that publishes more than one name or river name has no value for that field. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | One request in flight, as the Environment Agency asks. Inspect with `rr.policy("uk_ea")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | [Open Government Licence v3](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/) (`OGL 3`) |
| Agency documentation | [Hydrology API reference](https://environment.data.gov.uk/hydrology/doc/reference), [Hydrological open data on data.gov.uk](https://www.data.gov.uk/dataset/98a4d46e-23e7-4430-883c-9e5f14645e8f/hydrological-open-data) |
