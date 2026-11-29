# Ireland EPA HydroNet: series identity and physical meaning

Establish Step 3 of the `ie_epa` port: what each published value means
physically. Each product claims only facts supported by HydroNet evidence and
leaves the rest explicitly unknown. Users can then filter, convert time and
compare stations without unsupported claims. Implementation of this vision
completes [#1100](https://github.com/RivRetrieve/RivRetrieve/issues/1100), Step 3
of [Program #875](https://github.com/RivRetrieve/RivRetrieve/issues/875). Follow
[Step 3 of the provider-port guide](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning),
the [Program plan](2026-11-27-ireland-epa-hydronet-porting-plan.md), the
[Step 1 vision](2026-11-27-ireland-epa-hydronet-source-scope-and-access.md) and
the [Step 2 vision](2026-11-28-ireland-epa-hydronet-station-catalogue-and-metadata.md).

Work on `port/ie-epa` and target it with every pull request for this Effort. Do
not merge provider code into `main`.

Step 3 delivers series definitions, catalogue physical facts, source-annotation
schemas, retained evidence, the research-record update and consistent
provider-page text. File choice, empty files and failures are Step 4
([#1102](https://github.com/RivRetrieve/RivRetrieve/issues/1102)). Provider
declaration and end-to-end retrieval are Step 5
([#1104](https://github.com/RivRetrieve/RivRetrieve/issues/1104)). The full user
guide is Step 7 ([#1103](https://github.com/RivRetrieve/RivRetrieve/issues/1103)).

## Starting point

Step 2 published four products, each read from one full-history file:
`stage_daily` (`S/complete_daymean.zip`), `stage_15min` (`S/complete_15min.zip`),
`discharge_daily` (`Q/complete_daymean.zip`) and `discharge_15min`
(`Q/complete_15min.zip`). `src/rivretrieve/_internal/providers/ie_epa/series.py`
establishes only quantity and unit (`m`, `m³/s`); every other fact is
`not_established`. Keep the existing product identifiers.

Each file is one `;`-separated CSV. It has `#` header lines (`Station Name`,
`Station Number`, `Station Parameter Name`, `Timeseries Name`, `Unit Symbol`,
`Rows`, and for stage `station_gauge_datum_unit`), then a column header. No
header states a time zone. A sample of 15 stations across all seven regions,
taken on 2026-11-29, showed these files:

| File | `#Timeseries Name` | Columns |
| --- | --- | --- |
| `S/complete_15min`, `S/3_months` | `Cmd.Base` | `Timestamp;Value;Absolute Value;Quality Code Name` |
| `Q/complete_15min`, `Q/3_months` | `Cmd.Base` | `Timestamp;Value;Quality Code Name` |
| `S/complete_daymean` | `Day.Mean.Abs` | `Timestamp;Value;Quality Code Name;Absolute Value;AV Quality Code Name` (last two always empty) |
| `S/1year_daymean` | `Day.Mean.Abs` | `Timestamp;Value;Quality Code Name` |
| `Q/complete_daymean`, `Q/1year_daymean` | `Day.Mean` | `Timestamp;Value;Quality Code Name` |

The sample captures were provisional and are not archived evidence. #875
mentions `Cmd.RC` at station `31002` (discharge, 15-minute). The sample did not
show it. Figures below come from that sample: 15 stations, of which 13 have a
gauge datum, and 54 files, of which 31 are daily.

## Stage: two references, one changing datum

In the 15-minute stage file, `Value` is the level above the gauge's zero.
`Absolute Value` is that level plus the gauge datum. Within a period,
`Absolute Value − Value` is constant to the millimetre. It steps when the datum
changed: 8 of 13 sampled stations had steps, from 1 mm up to 6.295 m at
`LIM/19019`. Only the latest period matches the register's
`station_gauge_datum`. Daily stage carries only the absolute daily mean, so it
mixes datums across a station's history (`LIM/19019`: `1985-08-19` 6.875,
`2010-05-01` 0.104). The files and register name only today's datum. Today's
labels are `m OD Malin (OSGM02)`, `m OD Malin (OSGM15)`, `m OD (Poolbeg)`,
`m (TBM)` (a local temporary benchmark, not sea level), blank and `---`
(datum 0). At stations with a blank datum, `Absolute Value` is empty throughout
and daily stage holds no values.

Settled:

- `stage_15min` publishes two variants of one product, distinguished by
  `SourceSeries.variant`, as `dk_vanda` does for `result` and
  `resultElevationCorrected`
  (`src/rivretrieve/_internal/providers/dk_vanda/series.py`,
  `docs/providers/dk_vanda.md`):
  - the level above gauge zero, from `Value`, with `vertical_reference`
    `gauge_zero`;
  - the absolute level, from `Absolute Value`.
- `stage_daily` is the published absolute daily mean. Do not derive a daily
  relative stage; HydroNet does not publish one.
- For the absolute variant and `stage_daily`, leave `vertical_reference` and
  `vertical_datum` `not_established`. Sea level cannot be claimed: today's labels
  include `m (TBM)`, blank and `---`, and older periods sit on unnamed datums.
  `ie_opw` differs. It claims `vertical_reference="above_sea_level"` and leaves
  only `vertical_datum` unknown, so do not describe the two providers as
  equivalent here. Do not split series into datum periods.
- For the relative variant, `dk_vanda`'s `result` is precedent for recording
  the datum as `source_silent`.
- Keep the file header's `#station_gauge_datum_unit` as a non-identity series
  annotation on each absolute series. Describe it as the station's current datum
  only, which may not apply to earlier records. `vertical_datum` is a reserved
  annotation name, so use another name.
- Never merge relative and absolute stage into one series.

## Time: Irish clock labels with explicit offsets

The FAQ says "All data loggers are set to GMT to avoid the time changes in
Summer/Spring time." That describes the loggers. The exported timestamps are
Irish clock time (`Europe/Dublin`), converted from absolute instants:

- **Spring:** the skipped local hour has no rows in any sampled year from 1962
  to 2026. This includes sparse chart-digitised years, where uniform timestamps
  would place about 37 rows in skipped hours.
- **Autumn:** the repeated local hour appears twice, written in UTC order, with
  values continuing smoothly (`DUB/14057` `2016-10-30` `01:00`–`01:45` twice).
- **Daily labels:** each daily row is at 00:00 or 01:00. The hour equals the
  Dublin offset at 00:00 UTC on that date in all 31 sampled daily files. That
  includes the day-after switch in spring (`1985-03-31 00:00`,
  `1985-04-01 01:00`) and the 1968–71 year-round Irish Standard Time
  (`1969-12-15 01:00`, then `1971-11-01 00:00`).
- **OPW comparison:** `DUB/10047`–`10050` are also published by OPW Hydro-Data
  with explicit UTC (`Z`) timestamps. Over the 2024-03-21 to 2024-06 overlap,
  EPA and OPW 15-minute stage agree at no shift before 31 March and at a
  one-hour shift afterwards (`10047`, `10048`, `10050`). OPW's own records have
  every spring hour and no duplicates.

Settled, following RivRetrieve's native-label convention (`docs/architecture.md`,
"Time and incomplete results"; `docs/usage.md`, "Time labels and request
windows"):

- Return every timestamp exactly as published. Each row's `time_zone` is its true
  fixed offset: `+00:00` for GMT and `+01:00` for Irish summer time under the
  historical Europe/Dublin rules. Shift no timestamp.
- Resolve the repeated autumn hour by file order: the first copy is `+01:00` and
  the second `+00:00`. A naive "earliest" rule breaks monotonic order in sparse
  years (`COR/25044` `Q`, 1964).
- Do not use `Europe/Dublin` as the row zone. `rr.to_utc` resolves ambiguous IANA
  labels with the earlier instant, so both copies of a repeated hour would
  collapse (`src/rivretrieve/_internal/utc.py`).
- 15-minute request windows use these Irish clock labels. Daily date requests
  follow the established calendar facts (see Daily means).
- Do not contact the EPA about the time convention.

The engine constrains this. Row `time_zone` is a per-row column, but
`PhysicalFacts.time_zone` and `label_time` hold one value per fact segment.
`physical_window.native_window` shifts calendar bounds by that one fixed offset,
and `conversion.validate_native_rows` requires every row of a segment with
`label_time` set to carry that clock time.

Two fact segments per series appear to fit today's engine without change: GMT
rows with `+00:00`, and summer-time rows with `+01:00`. For daily products these
are labelled `00:00` and `01:00` respectively, both with day definition
`+00:00`. Confirm that and prefer it. A shared-engine change is a fallback,
needed only if the two-segment layout proves unworkable. It affects every
provider, so it would need maintainer agreement, the all-provider checks and
its own pull request rather than being folded into this port. Record the chosen
layout and why in the research record and the pull request. Setting `time_zone`
and `label_time` is a provider-wide claim; the evidence below must support it
across regions.

Step 3 delivers the offset rule and segment declarations, not the parser. Specify
the rule (historical Europe/Dublin offsets plus the file-order rule for the
repeated hour) in the series definitions and research record. Test the declared
segments with synthetic rows against clipping, row validation and `rr.to_utc` on
both sides of spring and autumn transitions. Applying the rule to genuine
responses during parsing is Step 5, and verification against retained
responses is Step 6. A small tested helper for the rule may be added now if
Step 5 can reuse it.

## Daily means

Recomputing daily values from the 15-minute files matches the published daily
values when the readings are time-weighted (linear interpolation) over
00:00–24:00 UTC. For example: `MON/03051` `Q` 2019 363/363 days, `COR/25044`
`S` 1969 339/339, `KIK/16047` `Q` 2015 363/363. Local-day and simple means
match far less often. Stage agrees to about 1 mm; the export is rounded to
3 decimals. The daily stage value is the mean of `Absolute Value`. The FAQ calls
these "daily mean values … calculated for each day in the period of record" and
does not define the day.

Settled, for `stage_daily` and `discharge_daily`:

- frequency `P1D`, statistic mean, temporal support calendar day, day definition
  `+00:00`, timestamp anchor start;
- each daily label (local 00:00 in winter, 01:00 in summer) is the instant
  00:00 UTC, with the row offset from the time section above;
- daily calendar-date clipping follows the established facts.

Discharge daily means are published for partial days. For example,
`LIM/29018` has 511 days with daily `Q` but blank daily `S`, such as
`2009-10-02` with 74 of 96 readings. Daily stage is blank on partial days. The
EPA chose to publish these means, and the calendar-day claim records that
choice. RivRetrieve does not judge completeness. State the behaviour in the
provider page and research record.

## 15-minute products

The FAQ says these are "instantaneous values of water level, taken at 15 minute
intervals". That holds only in the logger era, which starts between about 1998
and 2010 depending on the station. Earlier rows in the same files are chart
digitisations. They range from 2–6-minute breakpoints (`COR/25044` 1961–87) to
about one reading a day (`CAS/29070` 1976–92). Some carry seconds
(`DUB/08012` `1994-03-27 04:30:55`). Off-grid rows range from 0% to over 70% of
a file.

Settled, for `stage_15min` (both variants) and `discharge_15min`:

- statistic instantaneous, temporal support instantaneous, timestamp anchor
  measurement time;
- frequency `not_established`, as in `ie_opw`; do not split series by grid
  regularity;
- keep the product identifiers, which name the source file rather than a
  guaranteed cadence. The provider page states roughly when records become
  regular, and that `rr.find(frequency="PT15M")` does not return these products.

## Quality codes and gaps

Codes observed in the sample:

| File | Codes |
| --- | --- |
| `S` 15-minute | `Good`, `Unchecked`, `Fair`, `Suspect`, `Extrapolated`, `Excellent` |
| `S` daily | `Good`, `Unchecked`, `Fair`, `Suspect` |
| `Q` 15-minute and daily | `Good`, `Extrapolated`, `Unchecked`, `Fair`, `Suspect` |

The FAQ tables list `Good`, `Good,ed`, `Estimated`, `Suspect`, `Unchecked` and
`Missing` for water level, and `Good, WR`, `Extrapolated, BL>`,
`Extrapolated, BL<` and `Missing` for flow. Only `Good`, `Suspect` and
`Unchecked` were seen as written in the files. `Fair`, `Excellent` and plain
`Extrapolated` are not in the FAQ.

Settled:

- Preserve `Quality Code Name` verbatim as an observation annotation (`String`),
  with the [FAQ](https://epawebapp.epa.ie/Hydronet/output/html/FAQ.html) as
  `reference_url`. Describe the field without giving FAQ meanings to codes the
  FAQ does not define. Do not rank codes or emit per-row quality issues.
- A missing value is an empty `Value` with an empty code. There was no sentinel
  and no `Missing` string. Keep empty rows as unmeasured slots, including the
  gap markers one minute before data resumes (`MON/03051`
  `1990-08-30 12:39:00;;;`) and daily rows for dates without data.
- Keep negative stage values (`LIM/19019`, minimum −0.19 m).

## Evidence and research record

Recapture originals through the private archive's intake process. Continue
`research/ie-epa-source-access.md` in
[verification-evidence](https://github.com/RivRetrieve/verification-evidence);
do not start another record.

- Census every in-scope station's daily and rolling files. Sample full
  15-minute files across regions, eras, datum labels and DST transitions,
  including pre-1981 and 1968–71. Use it to confirm the time pattern and file
  order, check for `Cmd.RC` or other timeseries names, and complete the
  observed quality-code and column sets. Include `31002` for `Cmd.RC`.
- Retain the daily-mean recomputation and the `10047`–`10050` comparison with
  OPW. The comparison is supporting evidence, not a substitute for HydroNet
  originals.
- Record corrections to #875. In particular, daily means are time-weighted, and
  daily stage is absent at blank-datum stations.
- Record open unknowns with prepared, unsent questions: the names of earlier
  datums; the EPA's rule for publishing partial-day discharge means; and the
  undocumented export time convention, which could change silently. Sending
  them needs maintainer authorisation.

## Documentation

Update `docs/providers/ie_epa.md` to match the delivered facts:

- the two stage variants and the current-datum annotation;
- datum steps and mixed-datum daily stage;
- Irish clock labels with explicit offsets, and `rr.to_utc`;
- the GMT day and partial-day discharge means;
- irregular early 15-minute records;
- quality codes that differ from the FAQ.

Add a note to both `ie_epa` and `ie_opw` for the shared gauges `10047`–`10050`.
`ie_opw` labels readings in UTC and `ie_epa` in Irish clock time; they agree
after `rr.to_utc`. The `ie_opw` page is on `port/ie-opw`, so coordinate rather
than merge it. Post a safe public summary on #1100. Keep private material out of
this repository and public issues.

Left to the implementing agent: variant and annotation names, fact value
spellings, and which segment's facts the single catalogue product row carries. Also left to the agent: sampling mechanics and interim provider-page
wording.

Step 3 is complete when:

- the catalogue's physical facts and the annotation schemas match this vision;
- the catalogue rebuilds from retained evidence;
- the shared checks pass;
- the research record supports every adopted fact and records the remaining
  unknowns.
