# Ireland: EPA HydroNet

| Field | Value |
| --- | --- |
| Provider | `ie_epa` |
| Publisher | Environmental Protection Agency (EPA), HydroNet |
| Access | Open |
| Licence | CC BY 4.0 |

This page describes the packaged station catalogue, what each published value
means and how retrieval behaves. The full user guide comes in a later step of
the port.

## Terms

HydroNet data is licensed under CC BY 4.0. Use is subject to the notes, warnings
and conditions in the
[HydroNet disclaimer](https://epawebapp.epa.ie/Hydronet/output/html/disclaimer.html)
and [FAQ](https://epawebapp.epa.ie/Hydronet/output/html/FAQ.html). The disclaimer
asks users to make anyone they pass the data to aware of those conditions.

## Stations

The catalogue lists 385 river and stream gauges run by the EPA (snapshot of
2026-11-27): 129 active, 215 inactive and 41 suspended. A register station is
included when `RESPONSIBLE_BODY` is `Environmental Protection Agency`,
`object_type` is exactly `General;Surface water`, and its HydroNet station file
list names at least one water-level (`S`) or discharge (`Q`) `.zip` file other
than `Q/complete_gaugings.zip`.

`station_id` is the HydroNet `station_no` exactly as published, including
leading zeros and letter suffixes such as `34109A`.

The catalogue excludes:

- stations run by other bodies, even where HydroNet hosts their files
  (`26243`, `06036`, `38010`, `30111`, `18027`, `14049`);
- lakes, reservoirs and springs;
- stations with spot gaugings only;
- stations whose file list names no files, including `09045`.

`10047`–`10050` will also be published by `ie_opw`, the Office of Public Works
provider, which is still in development (see
[Shared gauges with ie_opw](#shared-gauges-with-ie_opw)). `09045` will be
available only there.

Coordinates are HydroNet's `station_latitude` and `station_longitude`. No EPA or
data.gov.ie statement gives their reference system, so `crs` is `unknown`.

## Products

| Product | HydroNet file | Series (`variant`) | Quantity | Unit | Frequency | Statistic |
| --- | --- | --- | --- | --- | --- | --- |
| `stage_daily` | `S/complete_daymean.zip` | `Value`, absolute daily mean | stage | m | `P1D` | mean |
| `stage_15min` | `S/complete_15min.zip` | `Value` (`relative`) | stage | m | unknown | instantaneous |
| `stage_15min` | `S/complete_15min.zip` | `Absolute Value` (`absolute`) | stage | m | unknown | instantaneous |
| `discharge_daily` | `Q/complete_daymean.zip` | `Value` | discharge | m³/s | `P1D` | mean |
| `discharge_15min` | `Q/complete_15min.zip` | `Value` | discharge | m³/s | unknown | instantaneous |

The product names follow the HydroNet file, not a guaranteed cadence. See
[15-minute files](#15-minute-files).

### Two stage references

The 15-minute stage file has two value columns, published as two variants of
`stage_15min`:

- `relative` is `Value`, the water level above the gauge zero. Its
  `vertical_reference` is `gauge_zero`. HydroNet does not say what the gauge zero
  is referenced to, so `vertical_datum` is `source_silent`.
- `absolute` is `Absolute Value`, the level above the gauge zero plus the
  station's gauge datum.

Without `variant`, a `stage_15min` selection covers both series. Select one with
`rr.pick(..., variant="relative")` or `variant="absolute"`. Within
`stage_15min`, the published column names `"Value"` and `"Absolute Value"` also
work; `stage_daily` also publishes a `Value` column. The two series are never
merged.

The gauge datum has changed over time at many stations. Within each period
`Absolute Value` minus `Value` is constant; it steps when the datum changed. In a
sample of 33 stations with a datum, 13 had steps, from 1 mm up to 6.295 m. At
`19019` the datum steps from 6.295 m to 0 on 2010-04-14. HydroNet names only the
current datum. The register's datum value matched the latest period at every
sampled station. Among the rolling three-month files, only at `17001` did the latest
period differ from the register's datum, by 6 mm. Older periods are on datums HydroNet does not name. The
current labels are `m OD Malin (OSGM02)`, `m OD Malin (OSGM15)`,
`m OD (Poolbeg)`, `m (TBM)` (a local temporary benchmark, not sea level), `---`
(datum 0) and blank. At stations with a blank
datum, `Absolute Value` is empty and daily stage holds no values.

For these reasons, `vertical_reference` and `vertical_datum` are unknown for the
`absolute` series and for `stage_daily`. Filters such as
`vertical_reference="above_sea_level"` do not select them. `ie_opw` describes its
own stage as above sea level, so do not treat the two providers' absolute stage
as equivalent.

`stage_daily` is the published daily mean of `Absolute Value`. It mixes datums
across a station's history. For example, daily stage at `19019` is 6.875 m on
1985-08-19 and 0.104 m on 2010-05-01, largely because the datum changed.
HydroNet publishes no daily mean of the relative level, and RivRetrieve does not
compute one.

Each absolute series carries the file's `#station_gauge_datum_unit` header as
the series annotation `station_gauge_datum_unit` (schema `ie_epa.station_datum`),
exactly as written. It names the station's datum when the file was exported. It
may not apply to earlier records.

## Time

HydroNet timestamps carry no offset. They follow the historical UK clock rules,
which have equalled Irish clock time since 18 April 1948: Greenwich Mean Time
(GMT) in winter and summer time, one hour ahead, in summer. The FAQ's statement
that "All data loggers are set to GMT" describes the loggers, not the exported
timestamps.

RivRetrieve returns every timestamp exactly as published. Each row's `time_zone`
is its fixed offset under the historical UK rules: `+00:00` for GMT and `+01:00`
for summer time, including the year-round `+01:00` from 1968 to 1971. The
earliest records also have `+02:00` rows, for the double summer time of 1943–45
and 1947; their daily values are labelled 02:00. Before 1948 these labels do not
always match Irish legal time. For example, winter 1946 labels are `+00:00`.

When the clocks go back, an hour repeats and appears twice in the file. The
first copy takes the earlier offset (`+01:00`, or `+02:00` during double summer
time) and the second the later one. The skipped hour when the clocks go forward
has no rows.

The second copy is recognised only where the labels step back. Sparse early
records can hold a repeated hour with no step back, for example a single reading
in it, or only readings from its second copy. Those readings take the earlier
offset, so a reading from the second copy converts to a UTC time one hour early.
The files carry nothing that resolves this. Daily values are unaffected.

Use `rr.to_utc(result)` to convert to UTC. A repeated hour then becomes two
distinct UTC hours. For example, stage at `14057` has the labels 2016-10-30
01:00 to 01:45 twice: first at `+01:00`, then at `+00:00`. After conversion they
are 00:00–00:45 and 01:00–01:45 UTC.
RivRetrieve does not use `Europe/London` or `Europe/Dublin` as the row zone,
because a zone name cannot tell the two copies of a repeated hour apart.

Each `ie_epa` series has a `+00:00`, a `+01:00` and a `+02:00` segment, so
`rr.pick(result, time_zone="+00:00")` keeps only the GMT rows of a result.

Request windows for 15-minute products use the published clock labels. A window
from 2016-10-30 01:00 to 01:59 includes both copies of the repeated hour.

## Daily means

Daily values are means over the GMT day, 00:00–24:00 UTC, labelled at the start
of the day. In winter the label is 00:00; in summer it is 01:00, the same instant
in summer time; under double summer time it is 02:00. The label hour changes the
day after each clock change, for example 1985-03-31 00:00 and 1985-04-01 01:00.

A date request selects the daily values whose GMT day falls on those dates,
whatever the label hour. For example, a request for 1985-04-01 returns the row
labelled 1985-04-01 01:00.

HydroNet publishes daily discharge means for partial days at many stations,
while daily stage is empty on those days. For example, `29018` has a daily
discharge value on 2009-10-02 from 74 of 96 readings, and no daily stage.
RivRetrieve keeps these values as published and does not judge their
completeness.

## 15-minute files

The FAQ describes these files as "instantaneous values of water level, taken at
15 minute intervals". Each value is a reading at its timestamp. Most long
records become regular 15-minute records between 1998 and 2007. Earlier rows in
the same files are digitised from charts. Some older gauges were digitised on a
15-minute grid from 1946 or the 1950s; elsewhere the spacing varies, and some
rows carry seconds, such as `1994-03-27 04:30:55` at `08012`. A few stations,
such as `29070` and `08012`, never become regular: up to about 75% of their rows
are off the 15-minute grid.

Because the spacing is not regular throughout, frequency is unknown for
`stage_15min` and `discharge_15min`. `rr.find(frequency="PT15M")` does not
return them; select them by product or by `statistic="instantaneous"`.

## Quality codes and missing values

Each row's `Quality Code Name` is kept exactly as written in the observation
annotation `quality_code_name` (schema `ie_epa.observation`). RivRetrieve does
not rank the codes or report them as issues. A 15-minute stage row has one code
for both `Value` and `Absolute Value`. Where `Absolute Value` is empty but
`Value` is not, the `absolute` series has an unmeasured slot that keeps the code
of `Value`.

The codes in the files differ from those in the
[HydroNet FAQ](https://epawebapp.epa.ie/Hydronet/output/html/FAQ.html). The
daily codes come from every station's files and the 15-minute codes from a sample
of 70 full-history files, so other codes may appear. The rolling three-month
files also contain `Pumping`.

| File | Codes |
| --- | --- |
| Stage, 15-minute | `Good`, `Unchecked`, `Fair`, `Suspect`, `Estimated`, `Extrapolated`, `Excellent` |
| Discharge, 15-minute | `Good`, `Extrapolated`, `Unchecked`, `Suspect`, `Fair`, `Estimated` |
| Stage, daily | `Good`, `Unchecked`, `Suspect`, `Fair`, `Estimated`, `Poor`, `Extrapolated`, `Excellent` |
| Discharge, daily | `Good`, `Extrapolated`, `Unchecked`, `Estimated`, `Suspect`, `Fair`, `Uncertain`, `Poor`, `Excellent` |

The FAQ defines `Estimated` only for water level, so it has no published meaning
for discharge. The FAQ does not list `Fair`, `Excellent`, `Poor`, `Uncertain`,
`Pumping` or plain `Extrapolated`, so those codes have no published meaning. The FAQ's
`Missing` code does not appear.

A missing value is an empty `Value` with an empty code; there is no sentinel
value and no `Missing` text. Empty rows, such as gap markers one minute before
data resumes and daily rows for dates without data, are kept as unmeasured slots.
Negative stage values are kept as published, such as −0.190 m at `19019`.

## Shared gauges with ie_opw

`10047`–`10050` are also published by `ie_opw`, the Office of Public Works
provider, which is still in development. `ie_opw` labels its readings in UTC;
`ie_epa` uses clock time. The `absolute` stage variant matches the `ie_opw`
stage values; `relative` differs from them by the datum. Before 31 March 2024
the two agree at the same label. After the change to summer time, the same
reading has a label one hour later in `ie_epa`, and the two agree after
`rr.to_utc`. The vertical facts still differ in meaning: `ie_opw` describes its
stage as above sea level, while `ie_epa` leaves the reference of its absolute
stage unknown.

## Downloads and updates

Each product is one file per station, such as
`CAS/34031/Q/complete_daymean.zip`, where `CAS` is the station's regional folder
in HydroNet. The files cannot be filtered by date, so every request downloads
the whole file, whatever period you ask for, and RivRetrieve then keeps only the
requested period. Daily files are small, at most about 148 KB compressed. A
`complete_15min.zip` file can be up to about 10 MB compressed; the median of 70
sampled files was 2.77 MB. Both
`stage_15min` series (`relative` and `absolute`) come from one download of
`S/complete_15min.zip`, so if that download fails, both series fail. Every other
file succeeds or fails on its own: a failed stage file does not prevent
discharge from being returned.

RivRetrieve reads only the full-history files `complete_daymean.zip` and
`complete_15min.zip`. It does not use the rolling `1year_daymean.zip` and
`3_months.zip` files, which hold nothing the full-history files lack.

The EPA regenerates the files about once a day, roughly between 09:40 and 13:05
UTC, with stations grouped by region. Daily discharge files usually end on the
regeneration date, with either an `Unchecked` mean of the partial day so far or
an empty row, and that row changes in later exports. For example, discharge at
`34031` for 2026-11-28 was 0.715 m³/s in one export and 0.671 m³/s in a later
export. Daily stage files usually end on the day before. At a few stations whose
files have stopped updating, both end weeks earlier.

Because the newest daily values change until the next exports, RivRetrieve
never returns or stores daily stage or discharge for the date of the download
(in UTC) or the day before. For example, a download on 2026-12-01 returns daily
values up to 2026-11-29. A later request that reaches those dates downloads the
file again. Use `stage_15min` and `discharge_15min` for the latest readings.

The 15-minute files and the older daily values are returned up to the file's
last row. A request for a period after the last row downloads the file again,
because the file cannot show whether the station has stopped or its newest data
has not yet been uploaded.

HydroNet does revise older values. Daily discharge published today differs from
the values in two earlier published copies of HydroNet data (EStreams, retrieved
in 2023, and the Irish hydrometric reference network, to 2022) over whole
periods at several stations, in some cases for decades of record. Quality codes
of recent months also change: at `24030`, 93 daily discharge codes from
2026-08-26 onwards changed from `Unchecked` to `Good` or `Extrapolated` between
two exports two days apart, with the values unchanged.

When a later request reuses a result saved in the local store, it returns the
saved values and quality codes. Revisions that HydroNet makes later are not
applied to the store, so saved values may differ from what HydroNet publishes
today. Use `cache="bypass"` to download the file again.

A file can end with rows that have no values. For example, discharge at `32004`
has its last value on 1980-04-18 and daily rows without values up to 2022-11-02.
These rows are unmeasured slots, not failures. A file can also contain no rows
at all (`#Rows;0`); such a request returns no observations and is downloaded
again next time.

A download is rejected as a failure for its series, and none of its rows are
returned, when the archive is damaged or truncated, holds anything other than
the one expected `.csv` file, or has a `#Rows` header that differs from the
number of rows in the file.

## Availability

HydroNet publishes no availability field. RivRetrieve reads it from each
station's file list:

- **available**: the list names the product's full-history file. A listed file
  counts as published even when it holds no values at capture. For example,
  `37016` and `33008` list `Q/complete_daymean.zip` but the files were empty on
  2026-11-27.
- **unknown**: the list does not name the file. A missing file is not an EPA
  statement that the series does not exist, so RivRetrieve never marks it
  `unavailable`. Unknown pairs can still be selected.

An `unknown` station-product is requested in the same way as an available one.
If HydroNet has since published the file, its data is returned. If the file
does not exist, HydroNet answers with HTTP 404 and the request is reported as a
failed request for that series. It is not treated as a
successful answer with no data, so a later request tries again.

Rolling files (`1year_daymean.zip`, `3_months.zip`) never set availability.
The register's free-text `DATA_AVAILABLE` field is not used either, because it
disagrees with the file lists at about 40 stations. For example, level-only
`25046` says "Water Level and Flow".

On 2026-11-27, 1,352 station-products were available and 188 unknown.

## Station metadata

`rr.metadata` reports `station_name`, the water body `WTO_OBJECT` as written,
and `CATCHMENT_SIZE` with its inline km² unit. Blank sizes are reported as
source nulls; `0.00 km²` values are kept as published. Elevation is not
reported: `station_gauge_datum` is a water-level datum, not a ground elevation.
