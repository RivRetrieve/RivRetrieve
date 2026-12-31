# Belgium (Flanders): Waterinfo VMM

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `be_vmm` |
| Country | Belgium (Flanders, plus cross-border stations in Wallonia, Brussels, and the Netherlands published on Waterinfo.be) |
| Published by | Vlaamse Milieumaatschappij (VMM), Waterinfo.be (aggregating VMM, Flemish provinces, polders, utilities, and cross-border partner networks) |
| Read from | Official VMM Waterinfo KiWIS REST service (`download.waterinfo.be/tsmdownload/KiWIS/KiWIS`, `datasource=1`) |
| Quantities | Discharge, stage, water temperature |
| Stations in the catalogue | 1,333 river gauges. Availability depends on station, series, and period |
| Station metadata | Station name, water-body name, catchment drainage area, and curated non-PII KiWIS station, network, and basin attributes (`extra=True`). See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | Anonymous KiWIS access is credit-limited by VMM; dedicated higher-quota tokens are available from VMM (`hydrometrie@waterinfo.be`). Inspect with `rr.policy("be_vmm")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Terms | Open reuse and commercial redistribution permitted under the [Vlaanderen Modellicentie voor gratis hergebruik v1.0](https://www.vlaanderen.be/digitaal-vlaanderen/onze-diensten-en-platformen/open-data/voorwaarden-voor-het-hergebruik-van-overheidsinformatie/modellicentie-gratis-hergebruik) with mandatory VMM source attribution (`https://waterinfo.vlaanderen.be`) |
| Agency documentation | [Waterinfo.be portal](https://www.waterinfo.vlaanderen.be/), [Open-data FAQ](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data), [VMM Disclaimer](https://vmm.vlaanderen.be/disclaimer) |

Retrieve one week of daily mean discharge at station `L01_428`,
`Gistel/Moerdijkvaart` on the Moerdijkvaart across Belgium's March 2024 clock
change:

```python
import rivretrieve as rr

selection = rr.find(
    provider="be_vmm",
    station="L01_428",
    quantity="discharge",
    frequency="P1D",
    statistic="mean",
)

result = rr.fetch(selection, start="2024-03-29", end="2024-04-04", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2024-03-29T00:00:00.000000,+01:00,0.403,m3/s
2024-03-30T00:00:00.000000,+01:00,0.81,m3/s
2024-03-31T00:00:00.000000,+01:00,0.934,m3/s
7
[]
```

The request returned seven daily means in m³/s from VMM's `DagGem` series.
`time_zone` stays `+01:00` across the 31 March daylight-saving transition
because VMM KiWIS stores every river series on fixed Central European Time
(`UTC+01:00`) throughout the year; see
[Time, missing values, and data status](#time-missing-values-and-data-status).

`cache="bypass"`, the default for live `rr.fetch` calls, queries VMM KiWIS
directly without reading or writing a local cache. Passing `cache="reuse"`
stores retrieved observations locally so repeated requests for covered periods
run offline. Passing `cache="refresh"` re-downloads cached intervals to pick up
upstream quality-control updates. This output was checked live on 2026-12-30.
Published values and quality codes can change during quality review. See
[Usage](../usage.md) for selection options and result handling.

## Who measures, and who publishes

Vlaamse Milieumaatschappij (VMM, the Flanders Environment Agency) publishes
Flanders' non-navigable watercourse hydrometry and continuous surface-water
monitoring through [Waterinfo.be](https://www.waterinfo.vlaanderen.be/) and its
public KISTERS KiWIS `queryServices` endpoint (`datasource=1`). Alongside VMM's
own hydrometric (`AOW_LIMNIGRAFEN`, including historical `HIS_*` and IoT gauges,
plus `AOW_MOBIEL` and `AOW_SEDIMENT`), water-quality
(`ARW_MPS`, `ARW_EC`, `ARW_EC_MOBIEL`), and cooperation (`AOW_SAMENWERKING`,
`AOW_SAMENWERKING_MOBIEL`)
stations, `datasource=1` distributes partner river stations owned by Flemish
provinces (`EXT_ANT`, `EXT_OVL`, `EXT_WVL`, `EXT_VBR`, `EXT_LIM`), polders,
utilities, and neighbouring regional agencies (`EXT_WALLONIE`, `EXT_BRUSSEL`,
`EXT_NL`).

All multi-owner and cross-border river gauges present on `datasource=1` are
retained in `be_vmm` without dropping stations that also appear in Wallonia's
`be_wal` catalogue. Inspect `site_no` and `dataowner` in
`rr.metadata(selection, extra=True)` to distinguish VMM stations from partner
or cross-border networks. Navigable Flemish waterways operated by Hydrologisch
Informatiecentrum (HIC, Vlaamse Overheid) live on a separate KiWIS server
(`hicws.vlaanderen.be`) outside `be_vmm`.

No API key or account is required for anonymous `be_vmm` retrieval. VMM applies
a rolling credit cap on anonymous KiWIS requests (`getRequestInfo` exposes
remaining credits); users needing high-volume access can request a dedicated
token directly from VMM (`hydrometrie@waterinfo.be`). Inspect RivRetrieve's
request policy offline with `rr.policy("be_vmm")` (see
[Request policies](../request-policies.md)).

The packaged `be_vmm` catalogue retains `1,333` geolocated river gauges with at
least one admitted discharge, stage, or water-temperature series (`1,333`
gauges across Belgium and Dutch border stations). Non-river monitoring sites
(meteorological, rainfall, soil moisture, deposition, heat, nitrate,
groundwater, virtual/working-folder shells, and `49` sewer overflows in
`ARW_OVERSTORT`), `16` coordinate-less shells, and `59` stations without
in-scope observed series are excluded. In v1, `393` hydraulic-structure
stations (`AOW_KUNSTWERK`, `AOW_SAMENWERKING_KUNSTWERKEN`,
`PROVINCIES_KUNSTWERKEN`, and `AOW_KUNSTWERKEN_IOT`: weirs, sluices, and
pumping structures) are also excluded, together with non-temperature
water-quality parameters (conductivity, dissolved oxygen, pH, turbidity, and
salinity).

## What you can retrieve

VMM KiWIS publishes `73` admitted observed series types across discharge, stage
(standard `H`, upstream `Hopw`, downstream `Hafw`, and historical `O.Hist.*`),
and water temperature (`Tw`):

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `Q` / `Pv.15` | `PT15M` | Unknown | m³/s | m³/s |
| `discharge` | `Q` / `P.60` | `PT1H` | Unknown | m³/s | m³/s |
| `discharge` | `Q` / `O.Hist.60` | `PT1H` | Unknown | m³/s | m³/s |
| `discharge` | `Q` / `DagGem` | `P1D` | Mean | m³/s | m³/s |
| `discharge` | `Q` / `DagMin` | `P1D` | Minimum | m³/s | m³/s |
| `discharge` | `Q` / `DagMax` | `P1D` | Maximum | m³/s | m³/s |
| `discharge` | `Q` / `MaandGem` | `P1M` | Mean | m³/s | m³/s |
| `discharge` | `Q` / `MaandMin` | `P1M` | Minimum | m³/s | m³/s |
| `discharge` | `Q` / `MaandMax` | `P1M` | Maximum | m³/s | m³/s |
| `discharge` | `Q` / `KalJaarGem` | `P1Y` | Mean | m³/s | m³/s |
| `discharge` | `Q` / `KalJaarMin` | `P1Y` | Minimum | m³/s | m³/s |
| `discharge` | `Q` / `KalJaarMax` | `P1Y` | Maximum | m³/s | m³/s |
| `discharge` | `Q` / `HydJaarGem` | `P1Y` | Mean | m³/s | m³/s |
| `discharge` | `Q` / `HydJaarMin` | `P1Y` | Minimum | m³/s | m³/s |
| `discharge` | `Q` / `HydJaarMax` | `P1Y` | Maximum | m³/s | m³/s |
| `stage` | `H` / `Pv.15` | `PT15M` | Unknown | m | m |
| `stage` | `H` / `P.60` | `PT1H` | Unknown | m | m |
| `stage` | `H` / `DagGem` | `P1D` | Mean | m | m |
| `stage` | `H` / `DagMin` | `P1D` | Minimum | m | m |
| `stage` | `H` / `DagMax` | `P1D` | Maximum | m | m |
| `stage` | `H` / `MaandGem` | `P1M` | Mean | m | m |
| `stage` | `H` / `MaandMin` | `P1M` | Minimum | m | m |
| `stage` | `H` / `MaandMax` | `P1M` | Maximum | m | m |
| `stage` | `H` / `KalJaarGem` | `P1Y` | Mean | m | m |
| `stage` | `H` / `KalJaarMin` | `P1Y` | Minimum | m | m |
| `stage` | `H` / `KalJaarMax` | `P1Y` | Maximum | m | m |
| `stage` | `H` / `HydJaarGem` | `P1Y` | Mean | m | m |
| `stage` | `H` / `HydJaarMin` | `P1Y` | Minimum | m | m |
| `stage` | `H` / `HydJaarMax` | `P1Y` | Maximum | m | m |
| `stage` | `Hopw` / `Pv.15` | `PT15M` | Unknown | m | m |
| `stage` | `Hopw` / `P.60` | `PT1H` | Unknown | m | m |
| `stage` | `Hopw` / `DagGem` | `P1D` | Mean | m | m |
| `stage` | `Hopw` / `DagMin` | `P1D` | Minimum | m | m |
| `stage` | `Hopw` / `DagMax` | `P1D` | Maximum | m | m |
| `stage` | `Hopw` / `MaandGem` | `P1M` | Mean | m | m |
| `stage` | `Hopw` / `MaandMin` | `P1M` | Minimum | m | m |
| `stage` | `Hopw` / `MaandMax` | `P1M` | Maximum | m | m |
| `stage` | `Hopw` / `KalJaarGem` | `P1Y` | Mean | m | m |
| `stage` | `Hopw` / `KalJaarMin` | `P1Y` | Minimum | m | m |
| `stage` | `Hopw` / `KalJaarMax` | `P1Y` | Maximum | m | m |
| `stage` | `Hopw` / `HydJaarGem` | `P1Y` | Mean | m | m |
| `stage` | `Hopw` / `HydJaarMin` | `P1Y` | Minimum | m | m |
| `stage` | `Hopw` / `HydJaarMax` | `P1Y` | Maximum | m | m |
| `stage` | `Hafw` / `Pv.15` | `PT15M` | Unknown | m | m |
| `stage` | `Hafw` / `P.60` | `PT1H` | Unknown | m | m |
| `stage` | `Hafw` / `DagGem` | `P1D` | Mean | m | m |
| `stage` | `Hafw` / `DagMin` | `P1D` | Minimum | m | m |
| `stage` | `Hafw` / `DagMax` | `P1D` | Maximum | m | m |
| `stage` | `Hafw` / `MaandGem` | `P1M` | Mean | m | m |
| `stage` | `Hafw` / `MaandMin` | `P1M` | Minimum | m | m |
| `stage` | `Hafw` / `MaandMax` | `P1M` | Maximum | m | m |
| `stage` | `Hafw` / `KalJaarGem` | `P1Y` | Mean | m | m |
| `stage` | `Hafw` / `KalJaarMin` | `P1Y` | Minimum | m | m |
| `stage` | `Hafw` / `KalJaarMax` | `P1Y` | Maximum | m | m |
| `stage` | `Hafw` / `HydJaarGem` | `P1Y` | Mean | m | m |
| `stage` | `Hafw` / `HydJaarMin` | `P1Y` | Minimum | m | m |
| `stage` | `Hafw` / `HydJaarMax` | `P1Y` | Maximum | m | m |
| `stage` | `H` / `O.Hist.60` | `PT1H` | Unknown | m | m |
| `stage` | `H` / `O.Hist.DagGem` | `P1D` | Mean | m | m |
| `temperature` | `Tw` / `Pv.15` | `PT15M` | Unknown | °C | °C |
| `temperature` | `Tw` / `P.60` | `PT1H` | Unknown | °C | °C |
| `temperature` | `Tw` / `DagGem` | `P1D` | Mean | °C | °C |
| `temperature` | `Tw` / `DagMin` | `P1D` | Minimum | °C | °C |
| `temperature` | `Tw` / `DagMax` | `P1D` | Maximum | °C | °C |
| `temperature` | `Tw` / `MaandGem` | `P1M` | Mean | °C | °C |
| `temperature` | `Tw` / `MaandMin` | `P1M` | Minimum | °C | °C |
| `temperature` | `Tw` / `MaandMax` | `P1M` | Maximum | °C | °C |
| `temperature` | `Tw` / `KalJaarGem` | `P1Y` | Mean | °C | °C |
| `temperature` | `Tw` / `KalJaarMin` | `P1Y` | Minimum | °C | °C |
| `temperature` | `Tw` / `KalJaarMax` | `P1Y` | Maximum | °C | °C |
| `temperature` | `Tw` / `HydJaarGem` | `P1Y` | Mean | °C | °C |
| `temperature` | `Tw` / `HydJaarMin` | `P1Y` | Minimum | °C | °C |
| `temperature` | `Tw` / `HydJaarMax` | `P1Y` | Maximum | °C | °C |

All source values arrive in canonical SI units (`m³/s`, `m`, and `°C`), so
RivRetrieve applies no numerical scaling. In `rr.series(...)`, `published_id`
and `variant` hold the numeric KiWIS time-series identifier (`ts_id`, such as
`"67032042"` for daily mean discharge at station `L01_428`). Historical parameter alias `Qhis` shares the same physical quantity and units
as `Q` and appears under the same canonical discharge series types. Calendar-year (`KalJaar*`, starting 1 January) and
hydrological-year (`HydJaar*`, starting 1 October) series remain distinct
series so both annual conventions can be selected separately.

The packaged catalogue lists `14,853` station-series pairs across `1,333`
gauges:

- **Discharge (`177` gauges, `2,577` series):** `15`-minute (`Pv.15`), hourly
  (`P.60`, `O.Hist.60`), daily, monthly, calendar-year, and hydrological-year
  aggregates.
- **Stage (`1,216` gauges, `9,702` series):** standard river stage (`H`),
  upstream (`Hopw`) and downstream (`Hafw`) river stage on non-structure
  stations, plus historical `O.Hist.60` and `O.Hist.DagGem` series.
- **Water temperature (`414` gauges, `2,574` series):** continuous water
  temperature (`Tw`) from VMM hydrometric and water-quality stations.

A station being listed does not guarantee that it has data for every quantity
or requested period (VMM KiWIS `coverage` metadata queries time out on
`datasource=1`, so per-series start and end dates are absent from the offline
catalogue). Inspect available series and station metadata offline before
narrowing a selection:

```python
import polars as pl

all_discharge = rr.find(provider="be_vmm", station="L01_428", quantity="discharge")
candidates = rr.series(all_discharge)
metadata = rr.metadata(all_discharge)

hourly_id = candidates.filter(pl.col("frequency") == "PT1H")["series_id"].item()
hourly_discharge = rr.pick(all_discharge, series_id=hourly_id)
```

## Stage references, coordinates, and metadata

Stage series behave differently between `15`-minute (`Pv.15`) and aggregated
(`.Abs`) series:

- **Aggregated `.Abs` stage (`P.60`, `Dag*`, `Maand*`, `KalJaar*`, `HydJaar*`
  for `H`, `Hopw`, and `Hafw`):** sets `vertical_reference="above_sea_level"`
  and `vertical_datum=None`. Most Flemish gauges reference Belgian TAW
  (*Tweede Algemene Waterpassing*), while cross-border Dutch and Walloon sites
  can carry local or blank datum labels, so vertical datum stays unset at the
  series level.
- **`15`-minute stage (`Pv.15`) and historical `O.Hist.*` stage:** leaves
  `vertical_reference=None` and `vertical_datum=None`. For `15m.Cmd.Pv.RelAbs`
  series, RivRetrieve reads KiWIS's `Absolute Value` column so historical
  gauge-zero shifts are handled internally by KiWIS and values align with `.Abs`
  aggregates (for example `14.426 m TAW` at `L05_407` where `Value` is
  `0.106 m` above gauge zero `14.32 m TAW`). For `15m.Cmd.Pv.Abs` series
  (provincial `EXT_OVL`/`EXT_ANT` sites), RivRetrieve reads `Value`. However,
  `238` of `239` `ARW_MPS`/`ARW_EC*` `stage_15min` stations carry an unset datum
  unit (`210` `ARW_MPS` stations with `station_gauge_datum="0.0"` and `28`
  `ARW_EC`/`ARW_EC_MOBIEL` stations with null `station_gauge_datum`; only one
  `ARW_MPS` station carries `unit="TAW"`), meaning their readings represent
  unreferenced water depth, not elevation above sea level. Check `site_no` and
  `station_gauge_datum_unit` in `rr.metadata(selection, extra=True)` before
  treating `15`-minute stage as elevation in m TAW.

Station metadata (`rr.metadata(selection)`) exposes `station_name` (`1,333/1,333`),
`water_body_name` from `river_name` (`437/1,333`), and `drainage_area_km2` from
`CATCHMENT_SIZE` (`229/1,333` positive values; blank entries and the single
`"0,00 km²"` placeholder map to `null`). RivRetrieve preserves VMM's published
`" km²"` numeric values verbatim without rescaling; however, `51` legacy `HIS_*`
gauges and three active gauges (`L07_28E`, `L02_459`, `L08_114`) carry values
above `2,000 km²` (up to `192,125.0 km²`, matching 100× hectare-magnitude
entries labelled `" km²"` by VMM, as seen in paired stations such as `L09_126`
`1,921.25 km²` vs `HIS_L_76` `192,125.0 km²`). Validate `drainage_area_km2`
before converting discharge to specific runoff. Both `elevation_m` and
`elevation_datum` are `null` because VMM leaves `station_elevation` unpopulated
on `1,330/1,333` gauges. Passing `extra=True` appends `14` curated non-PII
KiWIS columns (including `site_no`, `dataowner`, `Portal_Bekken`,
`station_gauge_datum`, and `station_gauge_datum_unit`; `station_gauge_datum`
and `station_status` reflect the `2026-12-30` snapshot, not a full historical
datum table). Inspect all declared columns and descriptions offline with
`rr.metadata_fields("be_vmm")`.

Coordinates (`latitude` and `longitude`) come verbatim from KiWIS WGS 84
columns (`crs="EPSG:4326"`).

## Record depth and query windowing

Long-running VMM gauges reach back to the early 1970s (for example daily
discharge from `1972-02-17` at `L01_491` Oostvleteren/Poperingevaart and
`1972-07-01` at `L06_342` Nederzwalm/Zwalmbeek, and historical `O.Hist.DagGem`
stage from `1972` on `HIS_*` stations). Because VMM's KiWIS server returns large payloads slowly on multi-year
sub-daily queries, RivRetrieve automatically splits sub-daily (`PT15M` and
`PT1H`) requests across bounded windows while requesting daily, monthly, and
yearly series in single spans. Use `cache="reuse"` when retrieving multi-year
high-resolution records so repeated runs read locally.

## Time, missing values, and data status

VMM Waterinfo follows a fixed-CET (`+01:00`) convention with one documented
historical exception:

- **Fixed CET `+01:00` timestamps:** RivRetrieve queries KiWIS with
  `timezone=UTC` for monotonic timestamps and expresses every series on fixed
  `+01:00` (`time_zone="+01:00"`), avoiding ambiguous autumn clock-change
  timestamps. Regular daily (`Dag*`), monthly (`Maand*`), calendar-year
  (`KalJaar*`), and hydrological-year (`HydJaar*`, anchored on 1 October)
  aggregates land at `00:00:00+01:00` (`23:00:00Z` the preceding UTC day) and
  mark the inclusive start of each interval (`timestamp_anchor="start"`).
  Regular daily selections match bare calendar dates inclusively. Because fixed
  `+01:00` is always one hour ahead of UTC, `rr.to_utc(result)` shifts
  timestamps back one hour cleanly.
- **Historical `O.Hist.DagGem` exception:** Historical daily mean stage series
  (`O.Hist.DagGem` on `64` `HIS_*` stations) arrive at `00:00:00Z`, which maps
  to `01:00:00+01:00`. RivRetrieve preserves those timestamps verbatim and
  leaves `day_definition` unset (`None`) on `O.Hist.DagGem`.
- **Missing slots:** Inside a recorded window, VMM emits explicit missing rows
  with `Value=null`, `Quality Code=-1`, and null quality labels. RivRetrieve
  preserves those rows with `value=null` (they are not dropped). Windows without
  stored records emit zero rows.

VMM emits `Quality Code`, `Quality Code Name`, and `Quality Code Description`
on every observation row (for example `10`/`110` `ExcellentM`/`ExcellentA`,
`30`/`100`/`130` `GoodM`/`GoodExt`/`GoodA`, `50`/`150` `ModerateM`/`ModerateA`,
`70`/`170` `Poor*`, `80`/`180` `Estimated*`, `90`/`190` `Suspect*`, `220`
`Default`, and `-1` on published missing slots). RivRetrieve preserves all
published observations without filtering or ranking and exposes all three
columns under observation schema `be_vmm.quality`:

```python
result = rr.fetch(selection, start="2024-03-29", end="2024-04-04")

# Field catalogue
print(rr.annotations(result).select("schema", "name", "dtype").rows())
# [('be_vmm.quality', 'quality_code', 'Int64'), ('be_vmm.quality', 'quality_code_name', 'String'), ('be_vmm.quality', 'quality_code_description', 'String')]

# Append to the canonical frame
annotated = result.to_polars(annotations=True)
print(annotated.select("time", "value", "quality_code", "quality_code_name").head(3).rows())
```

Output:

```text
[(datetime.datetime(2024, 3, 29, 0, 0), 0.403, 50, 'ModerateM'), (datetime.datetime(2024, 3, 30, 0, 0), 0.81, 50, 'ModerateM'), (datetime.datetime(2024, 3, 31, 0, 0), 0.934, 50, 'ModerateM')]
```

Both annotation outputs were checked live on 2026-12-30.

## Terms and citation

VMM publishes Waterinfo.be open data under the Flemish Government's
[Modellicentie voor gratis hergebruik Vlaanderen v1.0](https://www.vlaanderen.be/digitaal-vlaanderen/onze-diensten-en-platformen/open-data/voorwaarden-voor-het-hergebruik-van-overheidsinformatie/modellicentie-gratis-hergebruik)
(linked from the [VMM Disclaimer](https://vmm.vlaanderen.be/disclaimer)),
which grants a non-exclusive, worldwide right to reuse, reproduce, distribute,
publish, adapt, and commercially exploit the data with mandatory source
attribution:

> Bij hergebruik van de data vermeld je steeds als bron de VMM-website (bv. https://vmm.vlaanderen.be,  https://waterinfo.vlaanderen.be, www.zonderisgezonder.be ...) waar je de data hebt verkregen.

In code, `result.provenance.license` and `rr.describe("be_vmm")["license"]`
carry `"modellicentie voor gratis hergebruik Vlaanderen v1.0"`, and
`result.provenance.citation` and `rr.describe("be_vmm")["citation"]` carry the
verbatim attribution clause above. For scientific reproducibility, record the
VMM station identifier (`station_id`), KiWIS `ts_id` (`published_id`),
`dataowner` when using partner stations, requested period, and access date.

## Sources

Publisher portals, KiWIS API descriptors, and legal terms checked in December
2026:

- [Waterinfo.be portal](https://www.waterinfo.vlaanderen.be/) and
  [Open-data FAQ](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data):
  VMM web-services documentation, credit-limited anonymous access rules, and
  contact point (`hydrometrie@waterinfo.be`) for higher-quota tokens.
- [VMM Disclaimer](https://vmm.vlaanderen.be/disclaimer) and
  [Modellicentie voor gratis hergebruik Vlaanderen v1.0](https://www.vlaanderen.be/digitaal-vlaanderen/onze-diensten-en-platformen/open-data/voorwaarden-voor-het-hergebruik-van-overheidsinformatie/modellicentie-gratis-hergebruik):
  open-data reuse licence and mandatory VMM source attribution.
- [VMM KiWIS `queryServices` (`datasource=1`)](https://download.waterinfo.be/tsmdownload/KiWIS/KiWIS?service=kisters&type=queryServices&datasource=1):
  `getStationList` (`ca_sta` attributes, WGS 84 coordinates), `getTimeseriesList`
  (`73`-product cadence ladder across `Q`/`Qhis`, `H`/`Hopw`/`Hafw`, and
  `WT`/`Tw`), and `getTimeseriesValues` UTC query semantics.

The station count (`1,333`) and listed series count (`14,853`) describe the
packaged catalogue snapshot (2026-12-30). Live example outputs were checked on
2026-12-30. A successful example retrieval does not establish continuous
coverage across other dates, stations, or series. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the captured inputs, external GRDC-Caravan benchmark comparison, and
verification commands.
