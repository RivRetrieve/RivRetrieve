# Israel: Israel Water Authority

[Documentation index](../README.md) · [Usage](../usage.md)

> **Port in progress (Step 3 — Catalogue and physical semantics):** `il_iwa`
> currently exposes the verified offline station catalogue, station metadata, and
> Step 3 series physical facts across all five products (`rr.find`, `rr.series`,
> `rr.metadata`, `rr.describe`, `rr.provenance`). Live observation retrieval and
> complete provider documentation will follow in subsequent steps on `port/il-iwa`.

| | |
|---|---|
| Provider | `il_iwa` |
| Country | Israel |
| Published by | Government Authority for Water and Sewage — Hydrological Service (השירות ההידרולוגי) |
| Read from | Israel National Open Data Portal CKAN DataStore (`data.gov.il/api/3/action/`) |
| Quantities | Discharge, stage |
| Stations in the catalogue | 459 gauges from `hydro_station` (`248` with witnessed non-null observations across 5 products) |
| Station metadata | Hebrew station name, main drainage basin, and catchment area (`km2`). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("il_iwa")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Terms stated by publisher | `hydro_station` declares Creative Commons Attribution (`cc-by`); observation packages declare `other-open` governed by the Data.Gov.il Open Data License (`30/08/2025`), requiring source attribution (`בשימוש במידע, עליך לציין את מקור המידע.`) |
| Agency documentation | [Israel National Open Data Portal (Water Authority)](https://data.gov.il/organization/water_authority) |
