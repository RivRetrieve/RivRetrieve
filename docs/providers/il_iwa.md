# Israel: Israel Water Authority

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `il_iwa` |
| Country | Israel |
| Published by | Government Authority for Water and Sewage (Israel Water Authority), Hydrological Service (השירות ההידרולוגי) |
| Read from | Israel National Open Data Portal CKAN DataStore (`data.gov.il/api/3/action/`) |
| Quantities | Discharge and stage |
| Stations in the catalogue | 459 gauges from `hydro_station` (248 with verified non-null observations). Availability depends on quantity and period |
| Station metadata | Hebrew station name, catchment drainage area (`km2`), plus six Hebrew extra fields (`extra=True`). Inspect with `rr.metadata_fields("il_iwa")`; see [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("il_iwa")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| History available | Multi-period archive from hydrological year 1943/1944 to 2023/2024, plus annual-volume-only rows from 1921/1922; updated periodically rather than real-time |
| Terms | Data.Gov.il Open Data License with mandatory attribution. See [Terms and citation](#terms-and-citation) |
| Agency documentation | [Israel National Open Data Portal (Water Authority)](https://data.gov.il/organization/water_authority) |

RivRetrieve reads hydrometric datasets published by the Israel Water Authority on
Israel's National Open Data Portal (`data.gov.il`). Retrieve one week of daily
mean discharge at station `30120` (Senir, Ma'yan Barukh) in the Upper Jordan
basin:

```python
import rivretrieve as rr

selection = rr.find(
    provider="il_iwa",
    station="30120",
    quantity="discharge",
    frequency="P1D",
    statistic="mean",
)

result = rr.fetch(
    selection,
    start="2020-01-01",
    end="2020-01-07",
    cache="bypass",
)

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print([(issue.severity, issue.code) for issue in result.issues])
```

Output:

```text
time,time_zone,value,unit
2020-01-01T00:00:00.000000,unknown,2.32,m3/s
2020-01-02T00:00:00.000000,unknown,1.98,m3/s
2020-01-03T00:00:00.000000,unknown,1.79,m3/s
7
[('info', 'provenance.license_not_established')]
```

The request returned seven daily mean discharge values in m³/s from January 1 to
7, 2020, with the first three shown in the preview. Every timestamp carries
`time_zone="unknown"` because the publisher does not state a time zone in the
dataset metadata.

The informational issue `provenance.license_not_established` appears because the
Data.Gov.il Open Data License is a custom government licence without a short
identifier, so `rr.describe("il_iwa")` and `result.provenance` leave `license`
unset while recording the verbatim Hebrew attribution clause in `citation` (and
`rr.provenance("il_iwa")` records the verified verbatim Hebrew terms statements).
This informational issue does not report a failed retrieval. Check
[issues](../usage.md#issues) before interpreting a result.

`cache="bypass"` requests `data.gov.il` directly without reading or writing a
local cache. This output was checked live on 2026-12-19. Published values can
change if the agency updates its datasets, so a later retrieval need not
reproduce this output identically. See [Usage](../usage.md) for general selection
and result handling.

## Who measures, and who publishes

The Hydrological Service (`השירות ההידרולוגי`), part of the Government Authority
for Water and Sewage (Israel Water Authority), monitors surface water across
Israel and publishes hydrometric tables under the `water_authority` organisation
on Israel's National Open Data Portal (`data.gov.il`).

The packaged catalogue contains 459 gauges from the `hydro_station` registry.
Verified non-null observations were found at 248 of those gauges across the five
supported products. The remaining 211 gauges have `unknown` availability and stay
selectable in offline discovery, though being listed does not guarantee that a
gauge has data for a given quantity or period.

Station coordinates for 458 gauges are converted from Israel's statutory national
grid (Israeli Transverse Mercator, `EPSG:2039`, which is unstated in the CKAN
field metadata) to `EPSG:4326`. Station `17141` has missing coordinates in
`hydro_station` and is packaged with `crs="unknown"`. Station metadata leaves
core `water_body_name` and `elevation_m` null because `hydro_station` publishes
a main-stream drainage basin (`תחום התנקזות של נחל ראשי`) instead of an
individual watercourse and includes no station elevation column. Catchment area
(`שטח היקוות (קמ''ר)`) is preserved verbatim in km², including undocumented
values `99999` at karst headwater gauges `30110` (Banyas) and `30131` (Dan) and
`0` at gauge `23103` (Haro'a). Pass `extra=True` to `rr.metadata(...)` for the
six verbatim Hebrew extra columns, including the `שטח משותף` artificial
disturbance flag (15 stations with at least 20% reservoir or diversion
influence) and the informational-only operational status (`סטטוס תחנה נוכחי`,
reflecting the 18 December 2026 snapshot). Call `rr.metadata_fields("il_iwa")`
to inspect exact column names, types, and publisher notes.

Current scope covers river discharge and stage from `level_discharge`,
`hidrograph`, and `maxdischarge_yearlyvolume`. Springs (`spring_discharge`,
`spring_monthly_volume`), spot water-quality and water-temperature records
(`qual_per_hydro_station`, `jordan_hury_water_quality`), and lakes are outside
the current scope. Direct CSV downloads from `e.data.gov.il` return `HTTP 403` to
automated clients, so RivRetrieve reads the open CKAN DataStore JSON API
(`package_show` and `datastore_search`) without credentials.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `level_discharge`: `ספיקה יומית ממוצעת` (`level_discharge_daily_discharge`) | Daily (`P1D`) | Mean | m³/s | m³/s |
| `discharge` | `hidrograph`: `ספיקה` (`hidrograph_event_discharge`) | Unknown | Instantaneous | m³/s | m³/s |
| `stage` | `hidrograph`: `רום המים` (`hidrograph_event_stage`) | Unknown | Instantaneous | m | m |
| `discharge` | `maxdischarge_yearlyvolume`: `ספיקה מקסימלית` (`maxdischarge_annual_peak_discharge`) | Yearly (`P1Y`) | Maximum | m³/s | m³/s |
| `stage` | `maxdischarge_yearlyvolume`: `רום המים` (`maxdischarge_annual_peak_stage`) | Yearly (`P1Y`) | Unknown | m | m |

Discharge is returned in m³/s and stage in metres, with no numeric unit
rescaling. None of the five products uses `variant`. In `level_discharge`, the
1960 to 1980 period resource uses an alternate Hebrew unit spelling
(`מטר קוב/שניה` instead of `מ''ק/שניה`), which produces a second `facts_id` under
the same `series_id` while normalizing identically to `m3/s`.

`hidrograph` publishes irregular instantaneous event breakpoints rather than a
fixed-interval time series, so its `frequency` remains unknown. Adjacent
breakpoint segments can share an identical timestamp where a segment end
(`סיום קטע`) meets the next segment start (`התחלת קטע`) with different discharge
or stage values; RivRetrieve preserves both rows verbatim without deduplication.

`maxdischarge_yearlyvolume` publishes one annual record per station and
hydrological year. RivRetrieve anchors each row's `time` to the hydrological-year
start (`YYYY-10-01`) and preserves the verbatim peak measurement date and clock
time in observation annotations. Because `רום המים` in this dataset records the
water level concurrent with the annual peak discharge rather than a guaranteed
annual maximum stage, `maxdischarge_annual_peak_stage` leaves `statistic`
unknown.

## Source annotations and missing values

Each of the three source packages declares its own observation annotation schema:

- **`il_iwa.level_discharge`**:
  - `daily_volume_m3`: daily total runoff volume in cubic metres (`נפח יומי`),
    which preserves non-zero low-flow volume on days where the 2-decimal rounded
    daily mean discharge is `0.0`.
  - `hydrological_year`: publisher hydrological year label (`שנה הידרולוגית`,
    for example `2019/2020`).
- **`il_iwa.hidrograph`**:
  - `data_type`: verbatim Hebrew provenance qualifier (`סוג נתון`): `מדודים`
    (measured) or `משוחזרים` (reconstructed).
  - `flow_type`: verbatim Hebrew flow-regime qualifier (`סוג זרימה`), including
    `תקין` (normal), `גאות` (flood), `ביוב` (sewage or wastewater), `אחר`
    (other), and `תקין+אחר` (normal and other).
  - `record_type`: verbatim Hebrew breakpoint role (`סוג רשומה`): `התחלת קטע`
    (segment start), `נקודה פנימית` (interior point), or `סיום קטע` (segment
    end).
  - `hydrological_year`: publisher hydrological year label (`שנה הידרולוגית`).
- **`il_iwa.maxdischarge_yearlyvolume`**:
  - `hydrological_year`: publisher hydrological year label (`שנה הידרולוגית`).
  - `peak_date`: verbatim peak measurement date (`תאריך המדידה`, `DD/MM/YYYY`),
    or null on undated rows.
  - `peak_time`: verbatim peak clock time (`שעת המדידה`, `HH:MM:SS`), or null on
    undated rows.
  - `annual_volume_mcm`: annual total runoff volume in million cubic metres
    (`נפח שנתי (מלמ''ק)`), including historical annual-volume-only rows whose
    peak discharge and stage are null.
  - `notes`: verbatim Hebrew remark (`הערות`), or null when blank.

Pass `annotations=True` to `result.to_polars(...)` or `result.to_pandas(...)` to
attach observation annotations to measured rows (reusing `result` from the
opening example above):

```python
annotated = result.to_polars(annotations=True)
cols = ["time", "value", "daily_volume_m3", "hydrological_year"]
print(annotated.select(cols).head(3).write_csv(), end="")
```

Output:

```text
time,value,daily_volume_m3,hydrological_year
2020-01-01T00:00:00.000000,2.32,200206.08,2019/2020
2020-01-02T00:00:00.000000,1.98,171093.33,2019/2020
2020-01-03T00:00:00.000000,1.79,154955.09,2019/2020
```

Call `rr.annotations(result)` to inspect the declared schema summary and
`unmeasured_count`, or `rr.annotations(result, schema="il_iwa.level_discharge")`
to read the full slot table including unmeasured null rows. See
[Source annotations](../usage.md#source-annotations) for general options.

Dry zero-flow days (`value=0.0`, common in ephemeral desert wadis) remain
measured rows. Source rows whose observation value is null are kept out of
`result.data` and preserved as unmeasured annotation slots. Periods with no
published rows return no records, and failed requests are reported in
`result.issues` alongside any successful data.

## How far back, how recent, time zone, and vertical reference

All three datasets organise records by hydrological year running from 1 October
through 30 September (`YYYY/YYYY+1`). As checked on 2026-12-19:

- `level_discharge` spans hydrological years `1943/1944` to `2023/2024` across
  eight period resources.
- `hidrograph` spans `1943/1944` to `2023/2024` across four period resources.
- `maxdischarge_yearlyvolume` publishes peak discharge records from `1943/1944`
  to `2023/2024` in a single resource, plus earlier annual-volume-only rows
  starting `1921/1922` at Jordan, Deganya (`31198`) that are preserved as
  unmeasured annotation slots carrying `annual_volume_mcm`.

These CKAN datasets are periodically updated historical archives rather than a
real-time telemetry feed. Coverage at individual stations can be much shorter and
can contain multi-year gaps.

### Time zone and day definition

Publisher metadata does not specify a time zone or daily aggregation window, so
RivRetrieve returns `time_zone="unknown"` and leaves `day_definition` unknown.
Calling `rr.to_utc(result)` refuses conversion rather than guessing an offset.
Empirical cross-checks between `hidrograph` and `level_discharge` daily volumes
align with `00:00` to `24:00` calendar days rather than `08:00` to `08:00`, but
`day_definition` remains unknown because the publisher does not state it.

### Vertical reference and datum

Neither `vertical_reference` nor `vertical_datum` is stated in the CKAN
datasets. Jordan Valley gauges such as Jordan, Deganya (`31198`) report negative
stage values around `-212 m` (elevation below sea level), whereas coastal and
arid wadi gauges report positive values (for example `2.78` to `5.11 m` at
`2105` and `99.36` to `99.68 m` at `60190`). Do not compare stage magnitudes
across stations without confirming local datum information from the agency.

## Terms and citation

In the CKAN metadata, `hydro_station` declares Creative Commons Attribution
(`cc-by`), and the three observation packages (`level_discharge`, `hidrograph`,
`maxdischarge_yearlyvolume`) declare `other-open`, governed by the
[Data.Gov.il Open Data License](https://data.gov.il/he/terms-of-use) (updated
30/08/2025).

The publisher's verbatim Hebrew attribution clause states:

> בשימוש במידע, עליך לציין את מקור המידע.

In English, unofficially: when using the information, you must cite the source of
the information. Unofficially, the Data.Gov.il Open Data License grants a
worldwide, royalty-free, perpetual, non-exclusive licence for commercial and
non-commercial reuse, distribution, and derivatives, subject to mandatory source
attribution and prohibitions on misleading presentation or implying state
endorsement. **The original Hebrew Data.Gov.il Open Data License is the only
authoritative terms text; follow it directly when reusing or redistributing data.**

Because the Data.Gov.il licence has no short standard identifier,
`rr.describe("il_iwa")` and `result.provenance` carry the verbatim Hebrew
attribution clause in `citation` and leave `license` unset (`None`), which
triggers the informational `provenance.license_not_established` issue. Call
`rr.provenance("il_iwa")` to inspect the verified verbatim Hebrew `terms`
statements alongside `citation`.

Suggested citation (RivRetrieve suggestion, not publisher wording; follow the
original Hebrew Data.Gov.il licence terms above):

> Israel Water Authority, Hydrological Service, published on Israel's National Open Data Portal (Data.Gov.il, dataset `<dataset>`, accessed `YYYY-MM-DD`).

See `rr.policy("il_iwa")` or [Request policies](../request-policies.md) for
request pacing details.

## Sources

Publisher portal pages, datasets, and terms checked on 2026-12-17 through
2026-12-19:

- [Israel National Open Data Portal (Water Authority)](https://data.gov.il/organization/water_authority): agency organisation page and dataset list.
- CKAN dataset pages: [`hydro_station`](https://data.gov.il/dataset/hydro_station), [`level_discharge`](https://data.gov.il/dataset/level_discharge), [`hidrograph`](https://data.gov.il/dataset/hidrograph), and [`maxdischarge_yearlyvolume`](https://data.gov.il/dataset/maxdischarge_yearlyvolume).
- [Data.Gov.il Terms of Use and Open Data License](https://data.gov.il/he/terms-of-use): Data.Gov.il Open Data License updated 30/08/2025.
- Caravan extension Israel, Version 4 (Efrat Morin, Hebrew University of Jerusalem, DOI `10.5281/zenodo.7758516`): bounded hydrological cross-check against 10 randomly sampled matched gauges over `2019-10-01` to `2022-09-30` (10,905 aligned daily discharge pairs).

The station counts describe the packaged catalogue. The examples were retrieved
live on 2026-12-19. The [private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains commands, source checks, exact output, and limitations.
