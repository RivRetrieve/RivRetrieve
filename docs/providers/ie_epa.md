# Ireland: EPA HydroNet

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `ie_epa` |
| Country | Ireland |
| Published by | Environmental Protection Agency (EPA), from stations mostly owned by local authorities |
| Read from | HydroNet station files (`epawebapp.epa.ie/Hydronet`) |
| Quantities | Stage, discharge |
| Stations in the catalogue | 385 EPA river and stream gauges. Availability depends on station, product and period |
| Station metadata | Station name, water body and catchment size. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Licence stated by the EPA | Creative Commons Attribution 4.0 International (CC BY 4.0), with the conditions of the HydroNet disclaimer and FAQ |
| Agency documentation | [HydroNet](https://epawebapp.epa.ie/Hydronet/), [FAQ](https://epawebapp.epa.ie/Hydronet/output/html/FAQ.html), [Disclaimer](https://epawebapp.epa.ie/Hydronet/output/html/disclaimer.html), [data.gov.ie record](https://data.gov.ie/dataset/water-levels-and-flow) |

Retrieve one week of daily mean discharge at station `26029`, Dowra on the
Shannon, in early December 2015:

```python
import rivretrieve as rr

selection = rr.find(provider="ie_epa", station="26029", quantity="discharge", frequency="P1D")
result = rr.fetch(selection, start="2015-12-01", end="2015-12-07")

table = result.to_polars(annotations=True)
print(table.select("time", "time_zone", "value", "unit", "quality_code_name").write_csv(), end="")
print(sorted({(issue.severity, issue.code) for issue in result.issues}))
```

Output:

```text
time,time_zone,value,unit,quality_code_name
2015-12-01T00:00:00.000000,+00:00,16.0,m3/s,Good
2015-12-02T00:00:00.000000,+00:00,12.6,m3/s,Good
2015-12-03T00:00:00.000000,+00:00,5.61,m3/s,Good
2015-12-04T00:00:00.000000,+00:00,5.46,m3/s,Good
2015-12-05T00:00:00.000000,+00:00,50.3,m3/s,Extrapolated
2015-12-06T00:00:00.000000,+00:00,53.8,m3/s,Extrapolated
2015-12-07T00:00:00.000000,+00:00,11.2,m3/s,Good
[('info', 'provenance.citation_not_established')]
```

Each row is a daily mean published by the EPA, in m³/s. The label `00:00` with
`time_zone="+00:00"` marks the start of a day in Greenwich Mean Time (GMT). In
summer the same daily values are labelled `01:00` with `+01:00`; see
[Daily means](#daily-means). The flood peak on 5 and 6 December carries the
quality code `Extrapolated`, kept as HydroNet wrote it in the
`quality_code_name` annotation. RivRetrieve does not rank or filter these codes;
see [Quality codes and missing values](#quality-codes-and-missing-values). The
informational notice says that RivRetrieve packages no citation text for this
provider; see [Terms and citation](#terms-and-citation).

The request downloads the station's whole daily discharge file, which is small,
and keeps the requested week. `rr.fetch` uses `cache="bypass"` by default, so it
neither reads nor writes the local store. See [Usage](../usage.md) for selection
options, the local store and result handling.

## Who measures, and who publishes

Ireland's Environmental Protection Agency (EPA) runs the National Hydrometric
Programme with the local authorities. Most of its gauges are owned by county
and city councils. The EPA operates them with the local authorities,
processes the data and publishes it on HydroNet. HydroNet is also the register
of hydrometric stations for the whole island of Ireland. It lists stations of other bodies,
such as the Office of Public Works (OPW), but RivRetrieve reads only the files
the EPA publishes for its own gauges.

HydroNet is a set of static files. No account, key or session is needed.
RivRetrieve searches the packaged station catalogue offline, and `rr.fetch`
then downloads the station files over HTTPS.

The catalogue lists 385 river and stream gauges run by the EPA, from a snapshot
of 2026-11-27: 129 active, 215 inactive and 41 suspended. A station is included
when HydroNet names the EPA as the body responsible for it, classes it as a
surface-water station, and publishes at least one water-level or discharge file
for it other than spot gaugings. The catalogue therefore excludes:

- stations run by other bodies, even where HydroNet hosts their files
  (`26243`, `06036`, `38010`, `30111`, `18027`, `14049`);
- lakes, reservoirs and springs;
- stations with spot gaugings only;
- stations for which HydroNet publishes no files, including `09045`.

`station_id` is the HydroNet station number exactly as published, including
leading zeros and letter suffixes such as `34109A`. `10047`–`10050` are also
published by [`ie_opw`](ie_opw.md), the Office of Public Works provider (see
[Shared gauges with ie_opw](#shared-gauges-with-ie_opw)). `09045` is available
only there.

Coordinates are HydroNet's station latitude and longitude. No EPA or data.gov.ie
statement gives their coordinate reference system, so `crs` is `unknown`.

## What you can retrieve

Each station can have four products, one per HydroNet file. The 15-minute stage
file holds two value columns, published as two series:

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `stage` | `S/complete_daymean.zip`: `Value` (`stage_daily`) | `P1D` | Mean | m | m |
| `stage` | `S/complete_15min.zip`: `Value` (`relative`, `stage_15min`) | Unknown | Instantaneous | m | m |
| `stage` | `S/complete_15min.zip`: `Absolute Value` (`absolute`, `stage_15min`) | Unknown | Instantaneous | m | m |
| `discharge` | `Q/complete_daymean.zip`: `Value` (`discharge_daily`) | `P1D` | Mean | m³/s | m³/s |
| `discharge` | `Q/complete_15min.zip`: `Value` (`discharge_15min`) | Unknown | Instantaneous | m³/s | m³/s |

The product names follow the HydroNet file names, not a guaranteed cadence.
The 15-minute files are irregular in their early years, so their frequency is
unknown and `rr.find(frequency="PT15M")` does not select them. Select them with
`statistic="instantaneous"`; see [15-minute files](#15-minute-files). Values keep
their published units.

Without `variant`, a stage selection covers both 15-minute series. Select one
with `variant="relative"` or `variant="absolute"`, in `rr.find` or `rr.pick`.
Within `stage_15min`, the published column names `"Value"` and
`"Absolute Value"` also work. Every other product also publishes a `Value`
column, so narrow the selection by quantity and statistic (for example
`quantity="stage", statistic="instantaneous"`) before using `variant="Value"`. The two series are never merged.

## Two stage references

The two 15-minute stage series measure the same water level from different
references:

- `relative` is `Value`, the water level above the gauge zero. Its
  `vertical_reference` is `gauge_zero`. HydroNet does not say what the gauge
  zero is referenced to, so `vertical_datum` is `source_silent`.
- `absolute` is `Absolute Value`, the level above the gauge zero plus the
  station's gauge datum.

The gauge datum has changed over time at many stations. Within each period
`Absolute Value` minus `Value` is constant, and it steps when the datum changed.
Steps range from millimetres to metres. At `19019`, for example, the datum steps
from 6.295 m to 0 on 2010-04-14. HydroNet names only the current datum: labels
such as `m OD Malin (OSGM15)`, `m OD (Poolbeg)`, `m (TBM)` (a local temporary
benchmark, not sea level), `---` (datum 0) or blank. Older periods are on
datums HydroNet does not name, and the latest period can differ slightly from
the datum in the HydroNet register: at `17001` the rolling three-month file
implies a datum 6 mm away from it. Where the datum is blank, `Absolute Value` is
empty and daily stage holds no values.

For these reasons, `vertical_reference` and `vertical_datum` are unknown for the
`absolute` series and for `stage_daily`. Filters such as
`vertical_reference="above_sea_level"` do not select them.

`stage_daily` is HydroNet's daily mean of `Absolute Value`, so it mixes datums
across a station's history. Daily stage at `19019` is 6.875 m on 1985-08-19 and
0.104 m on 2010-05-01, largely because the datum changed. HydroNet publishes no
daily mean of the relative level, and RivRetrieve does not compute one.

Each absolute series carries the file's `#station_gauge_datum_unit` header,
exactly as written, as the series annotation `station_gauge_datum_unit`
(schema `ie_epa.station_datum`). It names the station's datum when the file was
exported and may not apply to earlier records.

## Shared gauges with ie_opw

`10047`–`10050` are also published by `ie_opw`, the Office of Public Works
provider (see [Shared gauges with ie_epa](ie_opw.md#shared-gauges-with-ie_epa)
on its page). The `absolute` stage variant matches
the `ie_opw` stage values; `relative` differs from them by the datum. `ie_opw`
labels its readings in UTC, while `ie_epa` uses clock time. Before 31 March 2024
the two agree at the same label. After the change to summer time on that date,
the same reading has a label one hour later in `ie_epa`, and the two agree after
`rr.to_utc`.

Matching values do not make the two providers' stage equivalent. `ie_opw`
describes its stage as above sea level, while `ie_epa` leaves the reference of
its absolute stage unknown. Do not treat `ie_epa` absolute stage as `ie_opw`
stage, or the reverse, without checking the datum yourself.

## Time and data status

### Clock-time labels

HydroNet timestamps carry no offset. They follow the historical UK clock rules,
which have matched Irish clock time since 18 April 1948: GMT in winter and
summer time, one hour ahead, in summer. The FAQ's statement that "All data
loggers are set to GMT" describes the loggers, not the exported timestamps.

RivRetrieve returns every timestamp exactly as published. Each row's
`time_zone` is its fixed offset under the historical UK rules: `+00:00` for GMT
and `+01:00` for summer time, including the year-round `+01:00` from 1968 to
1971. The earliest records also have `+02:00` rows for the double summer time
of 1943–45 and 1947. Before 1948 these labels do not always match Irish legal
time; winter 1946 labels, for example, are `+00:00`. RivRetrieve does not use
`Europe/London` or `Europe/Dublin` as the row zone, because a zone name cannot
tell the two copies of a repeated hour apart.

When the clocks go back, an hour repeats and appears twice in a 15-minute file.
The first copy takes the earlier offset (`+01:00`, or `+02:00` under double
summer time) and the second takes the later one. The hour skipped when the
clocks go forward has no rows. Use `rr.to_utc(result)` to turn the labels into
UTC, where the two copies become distinct hours. Request windows for 15-minute
products use the published clock labels, so a window that covers a repeated
label includes both copies.

The example below retrieves 15-minute stage at `16121`, Ballycullin D_S on the
Anner, around the clock change of 27 October 2019. It downloads the station's
whole `S/complete_15min.zip`, a file of more than 2 MB:

```python
import rivretrieve as rr

stage = rr.find(provider="ie_epa", station="16121", quantity="stage", statistic="instantaneous")
result = rr.fetch(stage, start="2019-10-27T00:45", end="2019-10-27T02:00")

relative = rr.pick(result, variant="relative")
absolute = rr.pick(result, variant="absolute")
table = (
    relative.data.select("time", "time_zone", relative="value")
    .with_columns(utc=rr.to_utc(relative).data["time"])
    .join(absolute.data.select("time", "time_zone", absolute="value"), on=["time", "time_zone"])
    .select("time", "time_zone", "utc", "relative", "absolute")
    .sort("utc")
)
print(table.write_csv(), end="")
```

Output:

```text
time,time_zone,utc,relative,absolute
2019-10-27T00:45:00.000000,+01:00,2019-10-26T23:45:00.000000,0.774,59.282
2019-10-27T01:00:00.000000,+01:00,2019-10-27T00:00:00.000000,0.767,59.275
2019-10-27T01:15:00.000000,+01:00,2019-10-27T00:15:00.000000,0.764,59.272
2019-10-27T01:30:00.000000,+01:00,2019-10-27T00:30:00.000000,0.76,59.268
2019-10-27T01:45:00.000000,+01:00,2019-10-27T00:45:00.000000,0.755,59.263
2019-10-27T01:00:00.000000,+00:00,2019-10-27T01:00:00.000000,0.752,59.26
2019-10-27T01:15:00.000000,+00:00,2019-10-27T01:15:00.000000,0.747,59.255
2019-10-27T01:30:00.000000,+00:00,2019-10-27T01:30:00.000000,0.743,59.251
2019-10-27T01:45:00.000000,+00:00,2019-10-27T01:45:00.000000,0.74,59.248
2019-10-27T02:00:00.000000,+00:00,2019-10-27T02:00:00.000000,0.737,59.245
```

The labels 01:00 to 01:45 appear twice: first with `+01:00`, then with
`+00:00`. In UTC they become 00:00–00:45 and 01:00–01:45, a continuous falling
record. The request window uses the published clock labels, so it includes both
copies of the repeated hour. Both variants share the same timestamps. In this
hour `absolute` is `relative` plus 58.508 m, the station's datum at the time.
`rr.pick` selects one variant at a time, because the two series are never
merged.

The second copy of a repeated hour is recognised only where the labels step
back. Sparse early records can hold a repeated hour with no step back, for
example a single reading in it, or only readings from its second copy. Those
readings take the earlier offset, so a reading from the second copy converts to
a UTC time one hour early. The files carry nothing that resolves this. Daily
values are unaffected.

Each `ie_epa` series has a `+00:00`, a `+01:00` and a `+02:00` segment, so
`rr.pick(result, time_zone="+00:00")` keeps only the GMT rows of a result.

### Daily means

Daily values are means over the GMT day, 00:00–24:00 UTC, labelled at the start
of the day. In winter the label is 00:00; in summer it is 01:00, the same
instant in summer time; under double summer time it is 02:00. The label hour
changes the day after each clock change, for example 1985-03-31 00:00 and
1985-04-01 01:00.

A date request selects the daily values whose GMT day falls on those dates,
whatever the label hour. A request for 1985-04-01, for example, returns the row
labelled 1985-04-01 01:00.

HydroNet publishes daily discharge means for partial days at many stations,
while daily stage is empty on those days. `29018`, for example, has a daily
discharge value on 2009-10-02 from 74 of 96 readings, and no daily stage.
RivRetrieve keeps these values as published and does not judge their
completeness.

### 15-minute files

The FAQ describes these files as "instantaneous values of water level, taken at
15 minute intervals". Each value is a reading at its timestamp. Most long
records become regular 15-minute records between 1998 and 2007. Earlier rows in
the same files are digitised from charts. Some older gauges were digitised on a
15-minute grid from 1946 or the 1950s; elsewhere the spacing varies, and some
rows carry seconds, such as `1994-03-27 04:30:55` at `08012`. A few stations,
such as `29070` and `08012`, never become regular: up to about 75% of their
rows are off the 15-minute grid. For this reason the frequency of
`stage_15min` and `discharge_15min` is unknown.

### Quality codes and missing values

Each row's `Quality Code Name` is kept exactly as written in the observation
annotation `quality_code_name` (schema `ie_epa.observation`). RivRetrieve does
not rank the codes or report them as issues. A 15-minute stage row has one code
for both `Value` and `Absolute Value`. Where `Absolute Value` is empty but
`Value` is not, the `absolute` series has an unmeasured slot that keeps the code
of `Value`.

The codes in the files differ from those in the
[HydroNet FAQ](https://epawebapp.epa.ie/Hydronet/output/html/FAQ.html). These
codes have been seen; other codes may appear:

| File | Codes |
| --- | --- |
| Stage, 15-minute | `Good`, `Unchecked`, `Fair`, `Suspect`, `Estimated`, `Extrapolated`, `Excellent` |
| Discharge, 15-minute | `Good`, `Extrapolated`, `Unchecked`, `Suspect`, `Fair`, `Estimated` |
| Stage, daily | `Good`, `Unchecked`, `Suspect`, `Fair`, `Estimated`, `Poor`, `Extrapolated`, `Excellent` |
| Discharge, daily | `Good`, `Extrapolated`, `Unchecked`, `Estimated`, `Suspect`, `Fair`, `Uncertain`, `Poor`, `Excellent` |

The FAQ defines `Estimated` only for water level, so it has no published
meaning for discharge. The FAQ does not list `Fair`, `Excellent`, `Poor`,
`Uncertain`, `Pumping` or plain `Extrapolated`, so those codes have no
published meaning. `Pumping` has been seen in the rolling three-month files and
may also appear in the full-history 15-minute files. The FAQ's `Missing` code
does not appear.

A missing value is an empty `Value` with an empty code. There is no sentinel
value and no `Missing` text. Empty rows, such as gap markers one minute before
data resumes and daily rows for dates without data, are kept as unmeasured
slots. Negative stage values are kept as published, such as −0.190 m at `19019`.

## Downloads and updates

Each product is one file per station, such as
`CAS/34031/Q/complete_daymean.zip`, where `CAS` is the station's regional folder
in HydroNet. The files cannot be filtered by date, so every request downloads
the whole file, whatever period you ask for, and RivRetrieve then keeps only the
requested period. Daily files are small, at most about 150 KB compressed. A
`complete_15min.zip` file can be up to about 10 MB compressed. Both
`stage_15min` series come from one download of `S/complete_15min.zip`, so if
that download fails, both series fail. Every other file succeeds or fails on its
own: a failed stage file does not prevent discharge from being returned.

RivRetrieve reads only the full-history files `complete_daymean.zip` and
`complete_15min.zip`. It does not use the rolling `1year_daymean.zip` and
`3_months.zip` files, which hold nothing the full-history files lack.

The EPA regenerates the files about once a day. The newest daily values change
until a later export: daily discharge files usually end on the export date with
either an `Unchecked` mean of the partial day so far or an empty row, and daily
stage files usually end on the day before. For this reason RivRetrieve never
returns or stores daily stage or discharge for the date of the download (in
UTC) or the day before. A download on 2026-12-01, for example, returns daily
values up to 2026-11-29, and a later request that reaches those dates downloads
the file again. Use `stage_15min` and `discharge_15min` for the latest readings.

The 15-minute files and the older daily values are returned up to the file's
last row. A request for a period after the last row downloads the file again,
because the file cannot show whether the station has stopped or its newest data
has not yet been uploaded. At a few stations whose files have stopped updating,
both daily files end weeks earlier.

HydroNet revises older values and quality codes, sometimes over decades of
record, and has removed some older values. Daily discharge at `31002` before
31 May 2000, for example, was published earlier but is now held as rows without
values. When a later request reuses a result saved in the local store, it
returns the saved values and quality codes. Revisions that HydroNet makes later
are not applied to the store, so saved values may differ from what HydroNet
publishes today. Use `cache="bypass"` to download the file again.

A file can end with rows that have no values. Discharge at `32004`, for
example, has its last value on 1980-04-18 and daily rows without values up to
2022-11-02. These rows are unmeasured slots, not failures. A file can also
contain no rows at all (`#Rows;0`); such a request returns no observations and
is downloaded again next time.

A damaged download, or one that does not match the expected HydroNet file
layout, is reported as a failure for its series, and none of its rows are
returned. Nothing from that download is saved to the local store, so the next
request downloads the file again.

HydroNet publishes no request rate limit. By default RivRetrieve downloads one
file at a time and starts at most one download per second. `rr.policy("ie_epa")`
shows this setting (service `ie_epa.hydronet`); see
[Request policies and rate limits](../usage.md#request-policies-and-rate-limits)
for how to change it.

## Availability

HydroNet publishes no availability field. RivRetrieve reads availability from
each station's file list:

- **available**: the list names the product's full-history file. A listed file
  counts as published even when it holds no values. For example, `37016` and
  `33008` list `Q/complete_daymean.zip`, but the files were empty on
  2026-11-27.
- **unknown**: the list does not name the file. A missing file is not an EPA
  statement that the series does not exist, so RivRetrieve never marks it
  `unavailable`.

On 2026-11-27, 1,352 station-products were available and 188 unknown. An
`unknown` station-product can still be selected and is requested in the same
way as an available one. If HydroNet has since published the file, its data is
returned. If the file does not exist, HydroNet answers with HTTP 404, and the
request is reported as a failed request for that series rather than a
successful answer with no data, so a later request tries again.

The rolling files never set availability. The register's free-text
`DATA_AVAILABLE` field is not used either, because it disagrees with the file
lists at about 40 stations. Level-only `25046`, for example, says "Water Level
and Flow".

## Station metadata

`rr.metadata` reports `station_name`, the water body `WTO_OBJECT` as written,
and `CATCHMENT_SIZE` with its inline km² unit. Blank sizes are reported as
source nulls, and `0.00 km²` values are kept as published. Elevation is not
reported: the station's gauge datum is a water-level datum, not a ground
elevation. See [Station metadata](../station-metadata.md) for how these fields
are returned and compared across providers.

## Terms and citation

The [HydroNet disclaimer](https://epawebapp.epa.ie/Hydronet/output/html/disclaimer.html)
states:

> This data is open data and is licensed under a Creative Commons Attribution
> 4.0 International License (CC BY 4.0).

Access to HydroNet data "assumes implied acceptance" of the disclaimer's
conditions. Users accept the notes and warnings in the
[FAQ](https://epawebapp.epa.ie/Hydronet/output/html/FAQ.html) on the source,
reliability and use of the data. They are responsible for checking that the
data is fit for their purpose, and the EPA may "reprocess, revise, add to, or
remove any data". The disclaimer also states that HydroNet is not a flood
warning or flood forecasting service. Anyone who passes the data on must make
the recipient "fully aware of the notes, warnings and conditions of use", so
pass these conditions on with the data.

Both `rr.describe("ie_epa")` and `result.provenance` expose
`license="CC BY 4.0"`. No citation text was found in the sources checked for
this page, so `citation` is `null`, and RivRetrieve reports the missing citation
as an informational notice. CC BY 4.0 requires attribution. We suggest naming
the EPA and HydroNet as the source, along with the stations, products and
retrieval date.

## Sources

| Source | Checked |
|---|---|
| [HydroNet](https://epawebapp.epa.ie/Hydronet/): station register, regional folders, station file lists and station files | 2026-11-27 |
| [HydroNet disclaimer](https://epawebapp.epa.ie/Hydronet/output/html/disclaimer.html): licence and conditions of use | 2026-11-27 |
| [HydroNet FAQ](https://epawebapp.epa.ie/Hydronet/output/html/FAQ.html): network, data loggers, 15-minute values, quality codes | 2026-11-27 |
| [data.gov.ie: Water levels and flow](https://data.gov.ie/dataset/water-levels-and-flow): publisher record and licence | 2026-11-27 |
| [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/) | 2026-11-27 |

The station and availability counts describe the packaged catalogue snapshot of
2026-11-27. Both examples on this page were run live on 2026-12-01. They verify
one station, product and period each, not continuous history or national
coverage. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the captured files and exact output, together with the comparisons of
`ie_epa` daily discharge with the IHRN v2 and EStreams v1.0 benchmark datasets.
