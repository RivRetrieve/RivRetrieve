# South Africa (Inkomati-Usuthu): IUCMA Water DSS

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `za_iucma` |
| Country | South Africa (Inkomati-Usuthu Water Management Area) |
| Published by | Inkomati-Usuthu Catchment Management Agency (IUCMA) |
| Read from | IUCMA Water DSS v2 (`riverops.iucma.co.za/Dashboard/ApiGet/DashboardDataTable`, `JsTreeDataTable`, and `FeatureDetailDataTable`) |
| Quantities | Discharge |
| Stations in the catalogue | 48 river, canal, and dam-outflow gauging stations across four sub-basins (100 station-product pairs). Availability depends on station, product, and period |
| Station metadata | Station name (`feature_name`), plus extra `sub_basin` (`Crocodile`, `Inkomati`, `Sabie-Sand`, `Usuthu`). Core `water_body_name`, `drainage_area_km2`, and `elevation_m` are null. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | RivRetrieve applies its default pacing (`0.5 s` minimum interval, max 2 concurrent requests); IUCMA publishes no `robots.txt` or stated rate limits. Inspect with `rr.policy("za_iucma")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | None stated (`result.provenance.license` and `result.provenance.citation` are `None`; `rr.describe("za_iucma")` omits both keys). Check with IUCMA before redistributing data |
| Agency documentation | [IUCMA](https://www.iucma.co.za/), [IUCMA Water DSS](https://riverops.iucma.co.za/) |

Retrieve six days of daily mean discharge at station `X3H001`,
*Sabie at Sabie*, in the Sabie-Sand sub-basin:

```python
import rivretrieve as rr

selection = rr.find(
    provider="za_iucma",
    station="X3H001",
    quantity="discharge",
    frequency="P1D",
)

result = rr.fetch(selection, start="2020-01-01", end="2020-01-06", cache="bypass")

preview = result.to_polars().select("time", "time_zone", "value", "unit")
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2020-01-01T00:00:00.000000,+02:00,1.257,m3/s
2020-01-02T00:00:00.000000,+02:00,1.227,m3/s
2020-01-03T00:00:00.000000,+02:00,1.217,m3/s
2020-01-04T00:00:00.000000,+02:00,1.5,m3/s
2020-01-05T00:00:00.000000,+02:00,1.577,m3/s
2020-01-06T00:00:00.000000,+02:00,1.447,m3/s
6
[('info', 'provenance.license_not_established'), ('info', 'provenance.citation_not_established')]
```

The request returned six daily mean discharge values in `m3/s` stamped in South
Africa Standard Time (`+02:00`). The informational issues
`provenance.license_not_established` and `provenance.citation_not_established`
reflect that IUCMA publishes no licence or prescribed citation text for Water
DSS downloads; retrieval itself succeeded (see
[Terms and citation](#terms-and-citation)). `cache="bypass"` queries IUCMA
directly without reading or writing a local cache. This output was checked live
on 2026-12-30. A successful example does not guarantee continuous coverage
across other stations, series, or periods. See [Usage](../usage.md) for
selection, caching, and result handling.

## Who measures, and who publishes

The **Inkomati-Usuthu Catchment Management Agency (IUCMA)** manages water
resources in the Inkomati-Usuthu Water Management Area of northeastern South
Africa (Mpumalanga and northern KwaZulu-Natal, bordering Eswatini and
Mozambique). IUCMA publishes real-time and merged historical flow observations
on its public **Water DSS** portal (`riverops.iucma.co.za`), combining
telemetry from South Africa's Department of Water and Sanitation (DWS) and
IUCMA's own Zednet sensor network. No API key or registration is required.

`za_iucma` covers the four sub-basins published in the Water DSS flow-gauge
registry: Crocodile (25 stations), Inkomati (12 stations), Sabie-Sand
(8 stations), and Usuthu (3 stations). Station identifiers (`station_id`) use
South African DWS hydrometric codes (`X1H*`, `X2H*`, `X3H*`, and `W5H*`).
Coordinates are published natively in `EPSG:4326` (WGS 84) with no datum
transformation.

The `IUCMA/FlowGauges` registry includes natural river gauges alongside canal,
abstraction, and dam-outflow gauges (for example `X1H047` *Komatipoort Canal*,
`X2H042` *Karino Canal*, `X2H083` *Boschfontein Canal*, `X2H097` *Hazyview
Canal*, `X1H046` *Vygeboom Dam Outflow*, and `X2H072` *Kwena Dam Outflow*).
Inspect `station_name` with `rr.metadata(...)` if your analysis requires
unregulated river channels.

## What you can retrieve

RivRetrieve exposes the three discharge time-series families published on IUCMA
Water DSS v2. Across the 48 stations, the packaged catalogue holds 100
station-product pairs: 40 under `discharge_12min_dws`, 31 under
`discharge_12min_zednet`, and 29 under `discharge_daily_merged`. A station
being listed does not guarantee that it has observations for every requested
period.

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `DWS Real-time / Flows` (`discharge_12min_dws`, `variant="dws_realtime"`) | `PT12M` | Instantaneous | `m^3/s` | `m3/s` |
| `discharge` | `Zednet Real-time / Flows` (`discharge_12min_zednet`, `variant="zednet_realtime"`) | `PT12M` | Instantaneous | `m^3/s` | `m3/s` |
| `discharge` | `MergedTS / Flow` (`discharge_daily_merged`, `variant="merged_daily"`) | `P1D` | Mean | `m^3/s` | `m3/s` |

RivRetrieve keeps IUCMA's numeric discharge values unchanged (`m^3/s` maps to
`m3/s`).

### Parallel real-time feeds (`dws_realtime` and `zednet_realtime`)

Twenty-three stations publish both `DWS Real-time` and `Zednet Real-time`
12-minute discharge series simultaneously. These two telemetry feeds come from
distinct loggers or processing paths and can report different values at the
same timestamp. For example, at `X2H006` (*Krokodil at Karino*) on
`2026-11-15 02:00 +02:00`, `discharge_12min_dws` reports `9.475 m3/s` while
`discharge_12min_zednet` reports `10.14 m3/s`. RivRetrieve therefore exposes
them as separate products and series variants rather than merging them. Filter
by `variant="dws_realtime"` or `variant="zednet_realtime"` in `rr.find(...)`
or `rr.pick(...)` (or inspect `product_id` in `result.data`) when querying
12-minute data.

### Merged daily discharge (`discharge_daily_merged`)

`MergedTS / Flow` (`discharge_daily_merged`) combines historical DWS verified
daily mean discharge with recent daily means computed from Zednet 12-minute
observations starting in April or May 2026. At 19 gauges, the historical DWS
segment begins on `1990-01-01` (`X2H006`) or `1999-09-01` (18 gauges); at the
remaining 10 gauges (including `W5H022`, `W5H026`, and `X2H046`), records begin
between April and September 2026.

Station `X3H023` (*Sabie at Emmet*) appears in the Water DSS tree under
`MergedTS / Flow` with an empty unit object and zero observations; RivRetrieve
excludes that empty placeholder from `discharge_daily_merged` while keeping
`X3H023` selectable under `discharge_12min_zednet`.

### Excluded upstream feeds

- **Processed moving averages:** `Zednet Real-time / Flows / ... / Processed`
  72-hour moving-average discharge series (`[72 hr Mov Av.]`, 4 series) are
  excluded.
- **Treaty targets and hydrological model outputs:** `Inco Maputo / Flows /
  Minimum` target series (4 series), `Models / AOA` projections (18 series),
  and 11 unlisted Crocodile forecast series extending into 2027 are excluded.
- **Non-river quantities:** Dam percentage-full storage (`MergedTS / % Full`,
  14 dams) and rainfall (`Zednet Real-time / Rainfall`, 25 rain gauges) are
  outside RivRetrieve's river observation scope.
- **Legacy v1 API:** IUCMA's deprecated `/v1/api/Service/*` endpoint is
  excluded; RivRetrieve queries only the current Water DSS v2 API.

### Station metadata caveats

Inspect available station-metadata columns with `rr.metadata_fields("za_iucma")`
and [Fields by provider](../station-metadata.md#fields-by-provider). IUCMA
Water DSS publishes station code (`feature_id`), station name (`feature_name`),
`EPSG:4326` coordinates, and sub-basin grouping (`sub_basin`), with no separate
river-name, drainage-area, or station-elevation fields. Core `water_body_name`,
`drainage_area_km2`, and `elevation_m` are therefore null.

## Source annotations

RivRetrieve attaches no observation annotations for `za_iucma`. The Water DSS
v2 JSON rows include status and workflow keys (`timeseries_value_status`,
`timeseries_value_validated`, `timeseries_value_approved`,
`timeseries_value_committed`, `timeseries_value_locked`, and `comment`), which
carry constant undocumented default values across sampled series and are
omitted.

## Time, time zones and availability

- **Time zone:** All timestamps are in South Africa Standard Time (`+02:00`,
  fixed year-round with no daylight saving time). Both 12-minute and daily
  series return `time_zone="+02:00"`.
- **Daily aggregation boundary:** Daily values are stamped at `00:00` (`+02:00`).
  Because IUCMA does not document the aggregation window of the historical DWS
  segment and the merged daily series splices two upstream processing chains,
  `day_definition` and `timestamp_anchor` remain unset (`not_established`) in
  `rr.series(...)`.
- **Archive reach:** Real-time 12-minute feeds (`discharge_12min_dws` and
  `discharge_12min_zednet`) begin around June to August 2025. Merged daily
  records (`discharge_daily_merged`) reach back to `1990-01-01` at `X2H006`,
  `1999-09-01` at 18 gauges, and April to September 2026 at 10 gauges.
- **Request chunking:** RivRetrieve splits 12-minute requests into 90-day
  windows and daily requests into 3,650-day (10-year) windows to keep JSON
  responses bounded.
- **Missing observations, empty windows, and failures:** IUCMA encodes missing
  observations both by omitting timestamps and by emitting explicit `null`
  values in JSON rows (for example `X1H001` under `discharge_12min_dws` on
  `2025-06-01T00:00:00`). RivRetrieve preserves explicit `null` values in
  `result.data` rather than dropping those rows. Requests over windows with no
  observations return an empty frame without error, while HTTP errors or
  unexpected response structures are reported in `result.issues`.
- **Caching:** `cache="bypass"` (the default) queries IUCMA directly;
  `cache="reuse"` stores and serves completed windows locally; `cache="refresh"`
  re-downloads cached intervals. See [Usage](../usage.md).

## Terms and citation

Neither the IUCMA Water DSS portal (`riverops.iucma.co.za`) nor the IUCMA
website (`iucma.co.za`) publishes an open-data licence, reuse terms, or a
prescribed citation for Water DSS downloads. Accordingly,
`result.provenance.license` and `result.provenance.citation` are `None` (and
`rr.describe("za_iucma")` omits both keys), and every retrieval emits
`provenance.license_not_established` and `provenance.citation_not_established`
as informational issues. Contact IUCMA directly before redistributing data.

**Suggested citation** (composed by RivRetrieve; IUCMA does not publish a
prescribed citation format):

> Inkomati-Usuthu Catchment Management Agency (IUCMA). *Water DSS River
> Operations Flow Data* (`riverops.iucma.co.za`), station [station_id],
> retrieved via RivRetrieve on [date].

## Sources

Official publisher pages and endpoints checked on 2026-12-30:

- [Inkomati-Usuthu Catchment Management Agency (IUCMA)](https://www.iucma.co.za/):
  agency overview and contact details.
- [IUCMA Water DSS](https://riverops.iucma.co.za/): public real-time and
  merged flow dashboard hosting the Water DSS v2 JSON endpoints
  (`DashboardDataTable`, `JsTreeDataTable`, and `FeatureDetailDataTable`).

Station (`48`) and station-product (`100`) counts describe the packaged
catalogue snapshot (`2026-12-30`). The opening example was checked live on
2026-12-30 and does not establish continuous coverage across other dates or
stations. The [private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
and [provider port record](https://github.com/RivRetrieve/RivRetrieve/issues/877)
retain source checks, verification evidence, and scope limits.
