# United Kingdom (England): Environment Agency Hydrology API

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `uk_ea` |
| Country | United Kingdom (England) |
| Published by | Environment Agency (EA) |
| Read from | Hydrology API (`environment.data.gov.uk/hydrology`) |
| Quantities | Discharge, river level (`stage`) and water temperature, as 15-minute and daily series |
| Stations in the catalogue | 2,984 stations, whether active, suspended or closed (19 December 2026). A listed station may not have data for every product or period |
| Station metadata | Station name, water-body name and drainage area, plus opening and closing dates, status and other agency identifiers as extra fields; no elevation. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | The EA asks bulk users to keep, ideally, one request in flight at a time and publishes no numeric rate. Inspect with `rr.policy("uk_ea")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | [Open Government Licence v3](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/) (`OGL 3`). See [Terms and citation](#terms-and-citation) |
| Agency documentation | [Hydrology API reference](https://environment.data.gov.uk/hydrology/doc/reference), [Hydrological open data on data.gov.uk](https://www.data.gov.uk/dataset/98a4d46e-23e7-4430-883c-9e5f14645e8f/hydrological-open-data) |

Find the gauge at Felsted on the River Chelmer, then retrieve five days of daily
mean discharge:

```python
import polars as pl
import rivretrieve as rr

stations = rr.metadata(rr.find(provider="uk_ea"))
felsted = stations.filter(
    pl.col("station_name") == "Felsted",
    pl.col("water_body_name") == "River Chelmer",
)
station_id = felsted["station_id"].item()
print(station_id)

selection = rr.find(
    provider="uk_ea",
    station=station_id,
    quantity="discharge",
    frequency="P1D",
    statistic="mean",
)
result = rr.fetch(selection, start="2020-01-01", end="2020-01-05")

readings = result.to_polars(annotations=["quality", "completeness"]).select(
    "time", "time_zone", "value", "unit", "quality", "completeness"
)
print(readings.write_csv(), end="")

print(result.issues)
```

Output:

```text
bf679fd0-8d8f-4815-a569-ec798d81f324
time,time_zone,value,unit,quality,completeness
2020-01-01T09:00:00.000000,+00:00,0.627,m3/s,Good,Complete
2020-01-02T09:00:00.000000,+00:00,0.604,m3/s,Good,Complete
2020-01-03T09:00:00.000000,+00:00,0.715,m3/s,Good,Complete
2020-01-04T09:00:00.000000,+00:00,0.914,m3/s,Good,Complete
2020-01-05T09:00:00.000000,+00:00,0.782,m3/s,Good,Complete
()
```

EA station identifiers are long codes, so look a station up by name first. The
lookup uses the packaged catalogue and works offline. Check the river as well as
the name: `Teddington` is on Carrant Brook, while the Thames gauge is
`Teddington Lock`. To search for part of a name, use
`pl.col("station_name").str.contains("Teddington")`.

If you know a gauge's National River Flow Archive (NRFA) number, search all stations
for it in the extra field `nrfaStationID`. Felsted is `37020`:

```python
all_stations = rr.metadata(rr.find(provider="uk_ea"), extra=True)
felsted = all_stations.filter(pl.col("nrfaStationID") == "37020")
```

The EA gives an NRFA number for 850 of the 2,984 stations.

Each value is the mean over the 24 hours from 09:00 GMT on the date shown (see
[Time](#time)). The empty tuple `()` means that retrieval reported no issues. This
output was checked live on 22 December 2026. The EA can revise values, and one
successful window does not show that the record is continuous.

## Who measures, and who publishes

The Environment Agency publishes readings from a network of stations across England
through its Hydrology API. Access is open and needs no account or key.

RivRetrieve includes only the EA's "Qualified" series, which it describes as
"qualified and quality checked versions of direct measurements". A reading in such a
series can still be marked `Unchecked`, `Suspect` or `Estimated`.

The EA also publishes rainfall, groundwater level, other water-quality measurements,
water temperature series labelled "Measured", and a separate real-time
flood-monitoring API. `uk_ea` does not include them.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `flow` (`discharge_15min_instantaneous`) | 15 minutes | Instantaneous | m3/s | m3/s |
| `discharge` | `flow` (`discharge_daily_mean`) | Daily | Mean | m3/s | m3/s |
| `discharge` | `flow` (`discharge_daily_min`) | Daily | Minimum | m3/s | m3/s |
| `discharge` | `flow` (`discharge_daily_max`) | Daily | Maximum | m3/s | m3/s |
| `stage` | `level` (`stage_15min_instantaneous`) | 15 minutes | Instantaneous | m | m |
| `stage` | `level` (`stage_daily_min`) | Daily | Minimum | m | m |
| `stage` | `level` (`stage_daily_max`) | Daily | Maximum | m | m |
| `temperature` | `TEMPERATURE` (`water_temperature_15min_instantaneous`) | 15 minutes | Instantaneous | °C | degC |
| `temperature` | `TEMPERATURE` (`water_temperature_daily_mean`) | Daily | Mean | °C | degC |
| `temperature` | `TEMPERATURE` (`water_temperature_daily_min`) | Daily | Minimum | °C | degC |
| `temperature` | `TEMPERATURE` (`water_temperature_daily_max`) | Daily | Maximum | °C | degC |

The second column gives the EA's `parameter` and, in brackets, RivRetrieve's
`product_id`. No `variant` is needed: a station has at most one series of each
product, so `quantity`, `frequency` and `statistic` select it. In these filters,
15 minutes is `"PT15M"`, daily is `"P1D"`, and the statistics are
`"instantaneous"`, `"mean"`, `"min"` and `"max"`. Values are returned without unit
conversion.

The EA does not publish a daily mean river level, and RivRetrieve does not calculate
one.

The catalogue lists discharge at 1,106 stations, river level at 2,638 and water
temperature at 41. A station listed for a quantity has all of that quantity's
products listed. RivRetrieve has not checked which listed series contain readings,
so availability is recorded as `unknown`, and some listed series have none.

## Gaps, delays and irregular readings

Do not rely on the API returning a continuous, regular time series. Check the
timestamps you receive before you count days, calculate averages or join series.
You can meet:

- **Late and uneven publication.** Recent periods arrive late, and products of the
  same station can end on different dates. The EA says that values are "subject to
  change after publication".
- **Sparse products.** Some series have few readings. An empty window can be exactly
  what the EA publishes.
- **Extra readings.** A series described as 15-minute can hold readings between the
  regular timestamps, and these can repeat a neighbouring value. At Wellow (NRFA
  number `53009`), on most days in 1979 to 1981, a discharge reading at `23:59:59`
  repeats the following midnight value, so a plain average counts it twice.
- **Irregular daily extremes.** Daily minimum and maximum readings are stamped at
  varying times of day. Their `date` can repeat or be missing from one row to the
  next.

Two examples from a small check in December 2026, which are not typical of all
stations:

- At three stations, daily minimum discharge has had only about four or five readings
  a month since mid-2024.
- On 20 December 2026, daily mean discharge at Felsted ran to 18 December, while daily
  maximum discharge ended on 9 November.

## Series and physical meaning

Each product at a station is one EA measure, identified by its published web address
(`published_id` in `rr.series(selection)`). RivRetrieve never merges two measures.

| Product | Temporal support | Day | What the timestamp marks |
|---|---|---|---|
| `discharge_15min_instantaneous`, `stage_15min_instantaneous`, `water_temperature_15min_instantaneous` | `instantaneous` | not applicable | unknown |
| `discharge_daily_mean` | `interval` | water day, `09:00+00:00` | start of the water day |
| `discharge_daily_min`, `discharge_daily_max`, `stage_daily_min`, `stage_daily_max` | `interval` | water day, `09:00+00:00` | unknown |
| `water_temperature_daily_mean`, `water_temperature_daily_min`, `water_temperature_daily_max` | `interval` | unknown | unknown |

### Time

- **Time zone:** every timestamp is GMT (`+00:00`), all year. During British Summer
  Time, timestamps are one hour behind local clock time.
- **Water day:** the EA calculates daily data "over a water day ... from 9am GMT one
  morning through to 8.59am GMT the following day". RivRetrieve records this as
  `day_definition="09:00+00:00"` for daily discharge and river level. Daily mean
  water temperature is stamped `00:00`, not `09:00`, and the EA does not say whether
  the water day covers temperature. The day is therefore left unknown for all three
  daily temperature products.
- **Timestamps as published:** RivRetrieve does not relabel readings. Daily mean
  discharge is stamped `09:00` on the day the water day starts.
- **Request windows:** `start` and `end` select on these timestamps, including for
  daily products. An `end` such as `"2020-01-05T08:00"` therefore excludes the daily
  mean stamped `09:00` on 5 January. See
  [Time labels and request windows](../usage.md#time-labels-and-request-windows).

### River level and station metadata

The EA publishes river level in "m (for meters with an unspecified datum)", so the
reference level and datum are recorded as not stated by the source (`source_silent`).
Do not compare levels between stations as heights above a common datum.

Some stations publish several names or river names. The shared `station_name` or
`water_body_name` is then empty, so a search on that column misses the station.
`rr.metadata(rr.find(provider="uk_ea"), extra=True)` lists every published value in
`label` and `riverName`. The EA's station listing gives no elevation. Use
`rr.metadata_fields("uk_ea")` for the meaning of each field.

### Reading annotations

Each reading can carry seven fields, kept exactly as the EA publishes them (schema
`uk_ea.readings`):

| Field | Meaning in the Hydrology API reference |
|---|---|
| `date` | "The date of the reading" |
| `quality` | Quality of the reading: `Good`, `Estimated`, `Suspect`, `Unchecked` or `Missing`. A `Missing` reading has no value |
| `completeness` | Whether the value is based on complete data: `Complete` or `Incomplete` |
| `qcode` | "Other qualifiers for this reading", such as `ExtrapolateUpperPart` |
| `valid`, `invalid`, `missing` | "Percentage of data points for aggregate value (e.g. daily mean)" that were valid, invalid or missing |

RivRetrieve does not rank quality codes or remove values because of them. The API
returns `valid`, `invalid` and `missing` as text such as `"9166"`, which is kept
unchanged. See [Source annotations](../usage.md#source-annotations) for how to include
these fields in a table.

### What the EA does not state

- The coordinate reference system of the published latitude and longitude, so `crs`
  is `unknown`.
- Whether daily water temperature uses the 09:00 GMT water day.
- What the timestamp (`dateTime`) marks, except on daily mean discharge.
- The scale of `valid`, `invalid` and `missing`.
- Whether `qcode`, the name used in responses, is the field that the API reference
  calls `qflag` in its table of quality flags.

## Missing values, empty windows and failures

Four results can look alike but mean different things:

| Result | Rows in `result.data` | Outcome | `result.issues` |
|---|---|---|---|
| The EA marks a reading `Missing` | A row with a null `value` and `quality` `Missing` | `success` | None |
| The EA has no readings in the window | None | `empty` | None |
| The EA no longer publishes the listed series | None | `no_match` | Warning `source.no_match` |
| The request failed, or its answer could not be read | None from that request | `failed` | An error, such as `source.request_failed` |

The outcome is the `status` of each entry in `result.outcomes`, and appears in the
`outcomes` column of `rr.series(result)`. Only `failed` leaves open whether the EA has
readings for that window. Timestamps that the EA omits stay absent; RivRetrieve does
not add rows for them.

One failed series does not discard the others. A long window is read in several
requests, so one series can return rows and also have a `failed` outcome. See
[Issues](../usage.md#issues).

When no readings are returned at all, the annotation columns are absent too. Naming
one, as in `annotations=["quality"]`, then raises `ValueError`; `annotations=True`
does not.

**Cached failures:** if a fetch with `cache="reuse"` or `cache="refresh"` fails once,
later cached fetches keep reporting that failure after the source recovers, although
the data they return are correct
([#1483](https://github.com/RivRetrieve/RivRetrieve/issues/1483)). Use the default
`cache="bypass"`, or run `rr.clear_cache("uk_ea")`, which deletes all cached `uk_ea`
observations.

## EA and NRFA records

[`uk_nrfa`](uk_nrfa.md) also provides daily discharge for many English gauges. The
two are separate providers, and RivRetrieve never joins their records or treats them
as equivalent.

- **What NRFA publishes:** quality-controlled daily data built from the original data
  of the measuring authorities, including the EA, Natural Resources Wales and the
  Scottish Environment Protection Agency.
- **Period:** NRFA records generally end earlier than the EA's.
- **Values:** daily flows from the two can differ for years at a time. This was seen
  by comparing EA data with the CAMELS-GB v2 dataset, which takes its daily flow from
  NRFA.
- **Dates:** at gauge `53009`, CAMELS-GB v2 daily flow is dated one day earlier than
  the EA's until the end of 1980. NRFA's current data were not checked for this.
- **Matching stations:** the EA publishes the NRFA number as `nrfaStationID`,
  available through `rr.metadata(..., extra=True)`. One number, `28007`, is given for
  two EA stations.

## Terms and citation

The API states its licence as `OGL 3`, the
[Open Government Licence v3](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).
The EA's data.gov.uk record gives this attribution statement, with the year as
published:

> © Environment Agency copyright and/or database right 2015. All rights reserved.

Both texts are available as `license` and `citation` in `rr.describe("uk_ea")` and
`result.provenance`. Because values can change, also record the station identifier,
product, requested period and retrieval date.

## Sources

Publisher pages checked between 18 and 22 December 2026:

- [Hydrology API reference](https://environment.data.gov.uk/hydrology/doc/reference):
  products, units, reading fields and the request for one request in flight.
- [Hydrological open data on data.gov.uk](https://www.data.gov.uk/dataset/98a4d46e-23e7-4430-883c-9e5f14645e8f/hydrological-open-data):
  attribution, GMT note and changes after publication.
- EA answers on the [water day](https://environment.data.gov.uk/support/faqs/275875350/275875633)
  and [GMT](https://environment.data.gov.uk/support/faqs/275875350/275875667).
- NRFA on [its role](https://nrfa.ceh.ac.uk/about-nrfa) and
  [gauged daily flow](https://nrfa.ceh.ac.uk/data/about-data/daily-flow-data/gauged-daily-flow-data).
- [CAMELS-GB v2](https://doi.org/10.5285/9a46d428-958f-4ac1-86eb-94eee70c0955): daily
  and hourly discharge compared with `uk_ea` at ten gauges, and hourly river level at
  eight. It shares
  source data with the EA and NRFA, so it does not test measurement accuracy.

Station and series counts describe the packaged catalogue of 19 December 2026.
Detailed records are in the
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme).
