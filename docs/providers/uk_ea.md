# United Kingdom (England): Environment Agency Hydrology API

[Documentation index](../README.md) · [Usage](../usage.md)

> **Port in progress:** `uk_ea` provides the offline station catalogue and
> retrieves observations for all 11 products (`rr.find`, `rr.fetch`,
> `rr.series`). Verification and full provider documentation are still to follow.

| | |
|---|---|
| Provider | `uk_ea` |
| Country | United Kingdom (England) |
| Published by | Environment Agency |
| Read from | Hydrology API (`environment.data.gov.uk/hydrology`) |
| Quantities | Discharge (`discharge`), river level (`stage`) and water temperature (`temperature`), as 15-minute and daily series. Only the Environment Agency's "Qualified" series ("qualified and quality checked versions of direct measurements") are included |
| Stations in the catalogue | 2,984 stations listed with at least one discharge, river level or Qualified water temperature series, whether Active, Suspended or Closed (19 December 2026) |
| Availability | Every station-product is `unknown`. The Environment Agency lists the series for the station, but RivRetrieve has not checked that readings exist, and some listed series have none |
| Coordinates | Latitude and longitude as published. The Environment Agency does not state their reference system, so `crs` is `unknown` |
| Station metadata | Station name, water-body name and drainage area (km²); no elevation. Where a station publishes more than one name or river name, that shared column is empty and `rr.metadata(selection, extra=True)` lists every published value. It also gives opening and closing dates, other agency identifiers, and station status and notes as listed on 19 December 2026. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | One request in flight, as the Environment Agency asks, and at least 1 second between request starts, a conservative RivRetrieve choice because no numeric rate is published. You can override both with `rr.RequestPolicy`. Inspect with `rr.policy("uk_ea")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | [Open Government Licence v3](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/) (`OGL 3`) |
| Agency documentation | [Hydrology API reference](https://environment.data.gov.uk/hydrology/doc/reference), [Hydrological open data on data.gov.uk](https://www.data.gov.uk/dataset/98a4d46e-23e7-4430-883c-9e5f14645e8f/hydrological-open-data) |

## Series and physical meaning

Each station-product is one Environment Agency measure, identified by its
published measure URI. RivRetrieve never merges two measures or chooses between
them.

| Product | Frequency | Statistic | Temporal support | Day | Timestamp anchor |
|---|---|---|---|---|---|
| `discharge_15min_instantaneous`, `stage_15min_instantaneous`, `water_temperature_15min_instantaneous` | `PT15M` | `instantaneous` | `instantaneous` | not applicable | unknown |
| `discharge_daily_mean` | `P1D` | `mean` | `interval` | water day, `09:00+00:00` | `start` |
| `discharge_daily_min`, `discharge_daily_max`, `stage_daily_min`, `stage_daily_max` | `P1D` | `min`, `max` | `interval` | water day, `09:00+00:00` | unknown |
| `water_temperature_daily_mean`, `water_temperature_daily_min`, `water_temperature_daily_max` | `P1D` | `mean`, `min`, `max` | `interval` | unknown | unknown |

- **Units:** discharge in m³/s, river level in m and water temperature in °C,
  as each measure publishes them.
- **Time zone:** every timestamp is GMT (`+00:00`). The Environment Agency
  states that all its hydrological data is recorded in GMT, so during British
  Summer Time values appear an hour older than local clock time.
- **Water day:** the Environment Agency calculates daily data "over a water day
  ... from 9am GMT one morning through to 8.59am GMT the following day".
  RivRetrieve applies this to the daily discharge and river level products and
  records it as `day_definition="09:00+00:00"`: the day starts at 09:00 at
  offset `+00:00`. Daily water temperature values are stamped `00:00`, so their
  day is left unknown.
- **River level datum:** the Environment Agency publishes river level in "m
  (for meters with an unspecified datum)". The vertical reference and datum
  are therefore recorded as not stated by the source (`source_silent`). Do
  not compare levels between stations as heights above a common datum.
- **Timestamps as published:** every reading keeps the Environment Agency's
  own `dateTime`. Daily mean discharge is stamped `09:00` on the day the water
  day starts. Daily minimum and maximum values carry varying times of day, which
  the Environment Agency does not explain. Their `date` can repeat or be
  missing from one row to the next. RivRetrieve does not relabel them.
- **Window clipping:** requests for daily products clip on these source
  timestamps, not on calendar dates.

### Reading annotations

Each reading can carry seven fields, kept exactly as the Environment Agency
publishes them (schema `uk_ea.readings`):

| Field | Meaning in the Hydrology API reference |
|---|---|
| `date` | "The date of the reading" |
| `quality` | Quality of the reading: `Good`, `Estimated`, `Suspect`, `Unchecked` or `Missing`. A `Missing` reading has no value |
| `completeness` | Whether the value is based on complete data: `Complete` or `Incomplete` |
| `qcode` | "Other qualifiers for this reading", such as `ExtrapolateUpperPart`. The reference's flag table calls this field `qflag` |
| `valid`, `invalid`, `missing` | "Percentage of data points for aggregate value (e.g. daily mean)" that were valid, invalid or missing |

RivRetrieve does not rank quality codes or remove values because of them. The
reference types `valid`, `invalid` and `missing` as integers, but the service
returns strings such as `"9166"`. Their scale is not stated, so they are kept as
published strings.

