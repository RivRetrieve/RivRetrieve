# Australia: Bureau of Meteorology (BoM)

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `au_bom` |
| Country | Australia |
| Published by | Bureau of Meteorology (BoM), Water Data Online |
| Quantities | Discharge, stage, water temperature |
| Stations in the catalogue | 8,120 river-gauge stations, all with at least one selectable series |
| Station metadata | Station name in core; site identifier, long name, georeference system, collecting agency, and WDTF regulation attributes in `extra=True`. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("au_bom")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by BoM | Creative Commons Attribution (see [Terms and citation](#terms-and-citation)) |
| Agency documentation | [Water Data Online](https://www.bom.gov.au/waterdata/) |

No credentials are required for catalogue browsing or retrieval. Retrieve
five days of published daily mean stage at station `410730`:

```python
import rivretrieve as rr

selection = rr.find(
    provider="au_bom",
    station="410730",
    quantity="stage",
    frequency="P1D",
    statistic="mean",
)

result = rr.fetch(selection, start="2026-10-28", end="2026-11-01", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit")
print(preview.write_csv(float_precision=3), end="")

print(result.data.height)
for issue in result.issues:
    print(f"{issue.severity}: {issue.message}")
```

Output:

```text
time,time_zone,value,unit
2026-10-28T00:00:00.000000,+10:00,0.607,m
2026-10-29T00:00:00.000000,+10:00,0.598,m
2026-10-30T00:00:00.000000,+10:00,0.591,m
2026-10-31T00:00:00.000000,+10:00,0.590,m
2026-11-01T00:00:00.000000,+10:00,0.593,m
5
```

The request returned five daily means in metres, each labelled with BoM's
stated `+10:00` offset. This output was checked on 2026-11-29. See
[Usage](../usage.md) for general selection and result handling.

## Who measures, and who publishes

BoM operates Australia's national water-data service, Water Data Online,
which republishes discharge, stage and water temperature records collected
by BoM and by state and territory water agencies across the country.
RivRetrieve reads Water Data Online's public web service (KiWIS). Station-level
collecting agency codes and names (`DATA_OWNER`, `DATA_OWNER_NAME`), together
with WDTF regulation codes and names (`WDTF_REGULATION`, `REGULATION_NAME`),
are available through `rr.metadata(selection, extra=True)`. Where BoM's station
list returns more than one row for the same `station_no`, RivRetrieve retains
the first returned row.

## What you can retrieve

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `DMQaQc.Merged.HourlyMean.HR` | Hourly | Mean | cumec | m3/s |
| `discharge` | `DMQaQc.Merged.DailyMean.24HR` (`variant="24hr"`) | Daily | Mean | cumec | m3/s |
| `discharge` | `DMQaQc.Merged.DailyMean.09HR` (`variant="09hr"`) | Daily | Mean | cumec | m3/s |
| `discharge` | `DMQaQc.Merged.DailyMax.24HR` | Daily | Max | cumec | m3/s |
| `discharge` | `DMQaQc.Merged.DailyMin.24HR` | Daily | Min | cumec | m3/s |
| `discharge` | `DMQaQc.Merged.MonthlyMean.CalMonth` | Monthly | Mean | cumec | m3/s |
| `discharge` | `DMQaQc.Merged.YearlyMean.CalYear` | Yearly | Mean | cumec | m3/s |
| `stage` | `DMQaQc.Merged.HourlyMean.HR` | Hourly | Mean | m | m |
| `stage` | `DMQaQc.Merged.DailyMean.24HR` | Daily | Mean | m | m |
| `stage` | `DMQaQc.Merged.DailyMax.24HR` | Daily | Max | m | m |
| `stage` | `DMQaQc.Merged.DailyMin.24HR` | Daily | Min | m | m |
| `stage` | `DMQaQc.Merged.MonthlyMean.CalMonth` | Monthly | Mean | m | m |
| `stage` | `DMQaQc.Merged.YearlyMean.CalYear` | Yearly | Mean | m | m |
| `temperature` | `DMQaQc.Merged.DailyMean.24HR` | Daily | Mean | °C | degC |
| `temperature` | `DMQaQc.Merged.DailyMax.24HR` | Daily | Max | °C | degC |
| `temperature` | `DMQaQc.Merged.DailyMin.24HR` | Daily | Min | °C | degC |
| `temperature` | `DMQaQc.Merged.MonthlyMean.CalMonth` | Monthly | Mean | °C | degC |
| `temperature` | `DMQaQc.Merged.YearlyMean.CalYear` | Yearly | Mean | °C | degC |

The source field is BoM's own `ts_name`. Only `DailyMean.24HR` and
`DailyMean.09HR` share one quantity, frequency and statistic
(`discharge`/Daily/Mean), so RivRetrieve names that one distinction with
`variant` (see [Discharge has two daily
means](#discharge-has-two-daily-means-selecting-by-quantity-alone-returns-both)
below); every other row's `ts_name` is unique under its own quantity,
frequency and statistic, so `variant` stays unset for it. Of the catalogue's
8,120 stations, 5,712 have at least one discharge series, 6,698 a stage
series and 2,848 a water-temperature series.

These units require no numerical scaling. Stage is water level; BoM does not
state a vertical datum for it, so RivRetrieve has not established one. Water
temperature has no hourly series; BoM publishes it at daily resolution and
coarser only. A station being listed for a quantity does not guarantee
observations for every period requested, and a successful short request does
not establish continuous historical coverage.

## Discharge has two daily means; selecting by quantity alone returns both

BoM publishes two different daily-mean discharge series for many stations:
one averaged over the calendar day, midnight to midnight
(`discharge_daily_mean_24hr`), and one averaged over the hydrological day,
9am to 9am (`discharge_daily_mean_09hr`), the convention used by the
independently published CAMELS-AUS streamflow dataset. These give different
values for the same date; neither is a less precise version of the other.

Nothing in RivRetrieve's physical selection filters (`quantity`, `frequency`,
`statistic`) distinguishes the two series, so a request without narrowing
retrieves both. BoM names this distinction itself, so RivRetrieve carries it
as a `variant` (`"24hr"` or `"09hr"`), the same mechanism used for
[an agency publishing more than one version](../usage.md#when-an-agency-publishes-more-than-one-version):

```python
import rivretrieve as rr

selection = rr.find(
    provider="au_bom",
    station="138020A",
    quantity="discharge",
    frequency="P1D",
    statistic="mean",
)
print(sorted(rr.series(selection)["product_id"].to_list()))

hydrological_day = rr.pick(selection, variant="09hr")
result = rr.fetch(hydrological_day, start="2026-10-28", end="2026-11-01", cache="bypass")

print(result.data["product_id"].unique().to_list())
print(sorted(rr.series(result)["variant"].drop_nulls().to_list()))
print(result.data.select("time", "value", "unit").write_csv(float_precision=3), end="")
```

Output:

```text
['discharge_daily_mean_09hr', 'discharge_daily_mean_24hr']
['discharge_daily_mean_09hr']
['09hr', '09hr']
time,value,unit
2026-10-28T09:00:00.000000,162.815,m3/s
2026-10-29T09:00:00.000000,105.281,m3/s
2026-10-30T09:00:00.000000,68.452,m3/s
2026-10-31T09:00:00.000000,45.926,m3/s
2026-11-01T09:00:00.000000,34.559,m3/s
```

`result.data` already holds only the requested variant's rows; no filtering
by `product_id` afterward is needed, though `result.data` itself has no
`variant` column (`rr.series(result)` does). Unlike `br_ana`'s
`bruto`/`consistido` pair, `rr.series(selection)["variant"]` is not yet set
before the request: BoM's own series identity, like its `series_id` (see
below), is confirmed only once a response names a concrete source series,
not from the offline catalogue alone. `rr.series(result)["variant"]` resolves
to `"09hr"` only once the response is back. Restricting by `variant` before
fetching still resolves correctly, as shown above, but warns
`selection.unresolved_inventory` on the way, since the catalogue cannot
settle the restriction by itself. Because of this, the request still fetches
both the `24hr` and `09hr` series over HTTP before discarding the one that
does not match, emitting a second warning (`source.no_match`) for the
discarded one; `result.data` ends up correct either way. Restricting an
already-fetched result instead has no such warnings, because the real
identities are known by then:

```python
full_result = rr.fetch(selection, start="2026-10-28", end="2026-11-01", cache="bypass")
narrowed = rr.pick(full_result, variant="09hr")
print(narrowed.data["product_id"].unique().to_list())
```

Output:

```text
['discharge_daily_mean_09hr']
```

On these same dates, the calendar-day mean (`variant="24hr"`) gives 103.069,
86.354, 52.289, 38.572 and 30.721 m3/s, a wide and genuine difference from
the hydrological-day mean above, not a rounding variation. Decide which one
you need before reading the values.

## Two source identities can share one product at one station

Separately from the `24hr`/`09hr` distinction above, BoM's own internal
catalogue sometimes carries two different source series identities
(`ts_id`) for what is otherwise the same quantity, frequency, statistic and
station, with no field in BoM's catalogue saying which one is current. At
station `138020A`, `discharge_daily_mean_24hr` is one such case. Continuing
the example above:

```python
calendar_day = rr.pick(selection, variant="24hr")
calendar_result = rr.fetch(calendar_day, start="2026-10-28", end="2026-11-01", cache="bypass")

catalogued = rr.series(calendar_result).filter(rr.series(calendar_result)["product_id"] == "discharge_daily_mean_24hr")
print(catalogued["series_id"].to_list())

print(calendar_result.data["series_id"].unique().to_list())
```

Output:

```text
['74d8ea8c938349f8fb941c40cea5a031637df8e30b6e432bba2d5871d263852f', 'ebf223503b5e04ccc59a003034e090aa476187965f1180d898a496e260f3b317']
['ebf223503b5e04ccc59a003034e090aa476187965f1180d898a496e260f3b317']
```

Two source identities are catalogued for this one product at this one
station, but only one of them returned rows for this period; the other
returned none. RivRetrieve keeps both as distinct `series_id` values rather
than guessing which one to discard, and both carry the same `variant`
(`"24hr"`): BoM names no distinction between the two, unlike the `24hr`/`09hr`
pair above. Check which one has rows rather than assuming either in advance;
the one that is empty today is not necessarily the one that will be empty for
a different period.

## Time and data status

BoM labels every returned timestamp with an explicit `+10:00` offset.
RivRetrieve returns that wall-clock value in `time`, paired with
`time_zone="+10:00"`: read both columns together, since the datetime column
itself is timezone-naive. BoM's service does not name a time zone (such as
AEST) for this offset, so RivRetrieve does not supply one.

Although BoM serializes every response in `+10:00`, daily, monthly and yearly
series remain anchored to the local standard time of the contributing state or
territory agency (`+08:00` in Western Australia, `+09:30` in South Australia
and the Northern Territory, `+10:00` in eastern states), with no daylight-saving
shift. As a result, `24HR` daily, monthly and yearly timestamps arrive at
`00:00` for `+10:00` series, `00:30` for `+09:30` series, and `02:00` for
`+08:00` series; `09HR` daily timestamps arrive at `09:00`, `09:30`, and
`11:00` respectively. Two series at the same station can use different local
anchors: for example, at South Australian station `A5131021`, daily discharge
is stamped at `00:00+10:00` while daily water temperature is stamped at
`00:30+10:00`. RivRetrieve preserves each returned `+10:00` timestamp verbatim
and records each populated series's established wall-clock anchor in
`label_time` (`00:00`, `00:30`, or `02:00` for `24HR`, monthly, and yearly
series; `09:00`, `09:30`, or `11:00` for `09HR` series).

BoM publishes a `Quality Code` and `Quality Code Name` per observation (for
example `10`/`quality-A`, `-1`/`quality-E`). RivRetrieve keeps the default
observation table in `result.data` unchanged and preserves both fields as
observation annotations, under schema `au_bom.quality`:

| Field | Type |
|---|---|
| `Quality_Code` | `Int64` |
| `Quality_Code_Name` | `String` |

Inspect available annotation fields and join them onto the observations
fetched at the start of this page:

```python
print(rr.annotations(result).select("schema", "name", "dtype", "row_count").write_csv(), end="")

annotated = result.to_polars(annotations=True).select("time", "value", "unit", "Quality_Code", "Quality_Code_Name")
print(annotated.write_csv(float_precision=3), end="")
```

Output:

```text
schema,name,dtype,row_count
au_bom.quality,Quality_Code,Int64,5
au_bom.quality,Quality_Code_Name,String,5
time,value,unit,Quality_Code,Quality_Code_Name
2026-10-28T00:00:00.000000,0.607,m,10,quality-A
2026-10-29T00:00:00.000000,0.598,m,10,quality-A
2026-10-30T00:00:00.000000,0.591,m,10,quality-A
2026-10-31T00:00:00.000000,0.590,m,10,quality-A
2026-11-01T00:00:00.000000,0.593,m,10,quality-A
```

This annotation output was checked on 2026-11-29 (`410730` stage from the
first example above; BoM revises recent observations as they move from
provisional status to final `quality-A`, so a quality code recorded here is
not a permanent property of that observation).

Both fields are published together or not at all, and either can be null even
when the other carries a value. These are BoM's own descriptions of the
observation's processing status, not a RivRetrieve quality judgement:
RivRetrieve does not filter observations by this code or rank them.

A published null remains a row with `value=null` rather than being dropped.
An absent observation supplies no row. A failed request remains an issue and
an identified outcome alongside independent successful records. Check
[issues](../usage.md#issues) before interpreting gaps or empty results.

A small number of stations carry physically implausible coordinates exactly as
BoM's own `getStationList` publishes them. Several Seqwater (Queensland)
stations report a longitude near -153.6° to -153.9° (the Pacific Ocean, not
Queensland), and a separate group reports a latitude near -85.5°
(Antarctica) alongside inconsistent longitudes. RivRetrieve preserves these
values unchanged rather than silently discarding or correcting them; check
a station's coordinates against another source before relying on them.

## Terms and citation

BoM's Water Data Online portal states:

> Unless otherwise noted, all material on this page is licensed under the Creative Commons Attribution Australia Licence

BoM's general copyright page separately gives this attribution wording where
a Creative Commons licence applies:

> Bureau of Meteorology, © Commonwealth of Australia. Licensed from the Commonwealth of Australia under a Creative Commons Attribution 4.0 International licence.

The two pages name different versions of a Creative Commons Attribution
licence (an Australian port versus the international 4.0 version) rather
than stating one consistent version for this service. `rr.providers()` and
the retrieved result's provenance record both of these statements; review
them yourself for your use before republishing BoM data.

## Sources

Publisher pages checked on 2026-11-04:

- [Water Data Online](https://www.bom.gov.au/waterdata/): the public web
  service (KiWIS) RivRetrieve reads.
- [BoM copyright page](https://www.bom.gov.au/other/copyright.shtml):
  general licence and attribution wording.

The station counts and series tables above describe the packaged catalogue.
The [private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the commands, retained source responses and the limits of these
checks, including a cross-check of the `24hr`/`09hr` distinction against the
independently published CAMELS-AUS v2 streamflow dataset.
