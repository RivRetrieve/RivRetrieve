# uk_ea series identity and physical meaning

Establish Step 3 of the `uk_ea` port. Each of the 11 products packaged in
Step 2 should carry only the physical facts that retained evidence supports.
Per-reading quality fields are kept as EA publishes them, and every other fact
stays explicitly unknown, with a reason. Unknown facts do not stop retrieval.
They do stop a filter or claim that depends on them from being satisfied.
Verified implementation of this vision completes
[Effort #592](https://github.com/RivRetrieve/RivRetrieve/issues/592); publishing
the vision alone does not. The port belongs to
[#346](https://github.com/RivRetrieve/RivRetrieve/issues/346), with shared UK
context on [#582](https://github.com/RivRetrieve/RivRetrieve/issues/582).

Follow [Step 3 of the provider-port guide](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning),
the [evidence guide](../../docs/maintenance/evidence.md), the
[Step 1 vision](2026-12-18-uk-ea-source-scope-and-access.md) and the
[Step 2 vision](2026-12-19-uk-ea-station-catalogue-and-metadata.md). Work on
`port/uk-ea` and target it with every pull request for this Effort. Do not merge
provider code into `main`; that waits for final review
([#598](https://github.com/RivRetrieve/RivRetrieve/issues/598)).

The decisions below were confirmed in a `grill-me` discussion of #592 on
19 December 2026.

## Starting point

Continue the private research record `research/uk-ea-source-access.md` in the
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
archive. Do not start another record. Its handoff table names the questions this
Effort answers. Retained material so far:

- **`uk_ea-access-2026-12-18-v1`:** the API reference
  (`uk-ea-hydrology-reference`), the data.gov.uk record
  (`uk-ea-dgu-hydrological-open-data`), and small readings examples for every
  product family at Felsted, Cosford and Evesham.
- **`uk_ea-catalogue-2026-12-19-v1`:** the full station listing and the measure
  inventories.

Step 2 packaged 11 products and 12,502 station-products on `port/uk-ea`. Quantity
and source unit are established. Frequency, statistic, temporal support, day
definition, time zone and datum are all `unknown`.

## Series identity

- Each station-product is one source series, identified by its measure `@id`,
  as Step 2 packaged it (namespace `uk_ea/measures`).
- No `SourceSeries.variant` is needed:
  - none of the 7,914 `waterLevel` measures carries a `qualifier`;
  - composite station notations were resolved in Step 2;
  - `observationType` is already part of each measure.
- If a later listing shows a qualifier on a river-level measure, or two
  in-scope measures for one product at one station, fail rather than merge or
  choose between them.

## Facts to establish

Adopt each fact only from a retained original, and cite it.

| Fact | Value | Evidence |
|---|---|---|
| Frequency | `PT15M` for 15-minute products, `P1D` for daily ones | `measures.period`, defined in the reference as "the period between successive readings, in seconds" |
| Statistic | instantaneous for 15-minute products; mean, min or max for daily ones | `measures.valueStatistic` ("whether the measured value is an instantaneous reading or a total, mean or maximum over the period") |
| Temporal support | instantaneous for 15-minute products; a one-day interval for daily ones, without claiming where the day starts | `period` and `valueStatistic` |
| Time zone | `+00:00` | the data.gov.uk record: "data is recorded in GMT and therefore during British Summer Time (BST) data may appear to be an hour old" |

Before adopting the time zone, check it against the data, as the guide requires
for provider-wide temporal facts:

- Retain 15-minute readings that span the spring and autumn clock changes at
  stations in several EA areas, covering flow, level and Qualified temperature.
- GMT data should show no missing hour in spring and no repeated hour in autumn.
- If any series breaks that pattern, keep the time zone `unknown` for the
  affected products and record the finding.

## Facts that stay unknown

### Water day for flow and level daily products

The six daily flow and level products (flow mean, min and max; level min and
max) keep `day_definition` `unknown`. Daily-mean flow also keeps
`timestamp_anchor` `unknown`. These facts change only if a retained EA statement
establishes them.

- **The lead.** EA is understood to calculate daily values over a "water day"
  from 09:00 GMT to 08:59 GMT the next day. A third-party FAQ quoting this could
  not be fetched.
- **The data agrees, but is not a source.** Daily-mean flow is stamped `09:00`.
  The ten Felsted daily-max rows in `uk-ea-readings-felsted-flow-max-86400-nov`
  fall in ten consecutive 09:00-to-09:00 days, one row per day.
- **Not a source either:** the NRFA 09:00–09:00 GMT convention.
- **Where to look.** Search EA publications for a statement that can be
  retained, such as the
  [hydrometric data feed user manual](https://assets.publishing.service.gov.uk/media/5a7cde67ed915d71e1e4e203/Hydrometric_data_feed_User_Manual_v1.0.pdf),
  and take any find through normal archive intake.
- **If a statement is found.** Adopt the day definition, and for daily means
  the `start` anchor, only for the products it covers. Use the readings as a
  consistency check.
- **If none is found.** Keep both facts `unknown` and include the question in
  the draft to EA (see below).

### Daily temperature

The four Qualified daily temperature products keep `day_definition` and
`timestamp_anchor` `unknown`, and stay in scope.

- Their daily means are stamped `00:00`, not `09:00`
  (`uk-ea-readings-evesham-temp-m-86400`), so a water-day statement may not
  cover them.
- 34 of the 41 daily-mean temperature measures returned no `latest` reading.
  That is for #586, not a reason to drop them.

### River-level datum

`vertical_reference` and `vertical_datum` stay `unknown`, with the source's own
reason as evidence:

- the reference defines `unitName` `m` as "meters with an unspecified datum";
- no river-level measure carries `datumType`.

## Timestamps and labels

- **Timestamp:** every row keeps EA's `dateTime` as published, with
  `ClippingAxis.SOURCE_TIMESTAMP`.
  - For daily min and max, `dateTime` is the moment of the extreme, so times
    vary through the day.
  - This follows the `si_arso` and `at_ehyd` monthly extremes, which keep
    their exact occurrence timestamps.
- **`date`:** EA's `date` field is kept as published, as an observation
  annotation, for every product.
  - It is the calendar date of `dateTime`, not necessarily the day a row
    summarises.
  - In the Felsted sample, `2026-11-01T00:00:00` carries `date` `2026-11-01`
    but falls in the water day that begins on 31 October.
  - Two rows can therefore share a `date`, and a `date` can be missing.
- **Nothing derived:** no relabelling to the start of a day, no RivRetrieve
  water-day annotation, and no `label_time` for these products.

## Observation annotations

Carry the six per-reading fields in a declared `AnnotationSchema`, as published
strings:

- `quality`: `Good`, `Estimated`, `Suspect`, `Unchecked`, `Missing`;
- `completeness`: `Complete`, `Incomplete`;
- `qcode`;
- `valid`, `invalid` and `missing`.

Rules for these fields:

- **No interpretation:** do not rank quality codes or treat any as preferred.
- **No rescaling:** do not rescale `valid`/`invalid`/`missing`.
  - The reference calls them "Percentage of data points", typed `xsd:int`.
  - Responses carry strings such as `"9166"` and `"833"`, which look like
    hundredths of a percent. That reading is unconfirmed.
- **Descriptions:** quote the reference, linking official `https` pages. They
  must record two discrepancies:
  - the reference's flag table names `qflag`, but responses use `qcode`;
  - `valid`/`invalid`/`missing` are documented as integers but arrive as
    strings.
- **Requesting them:** `valid`, `invalid` and `missing` appear only in the
  `full` view. Record that #586 must request it.
- **No per-row issues:** do not emit per-row informational issues for quality
  codes.

## Missing, empty and failed stay distinct

- **Missing reading:** the reference says a reading marked `Missing` carries no
  value. Keep it as a row with a null value and its annotations.
- **Empty window:** an existing measure with no readings in the window returns
  `HTTP 200` with `items: []`. That is not a missing value.
- **Unpublished measure:** a request for one, such as daily-mean level, returns
  `HTTP 404` and is reported as not published.
- **Malformed response:** raise `UnsupportedSourceStructureError`, or map it to
  `OutcomeStatus.FAILED` with `source.unsupported_structure`. Reserve
  `OutcomeStatus.UNSUPPORTED` for validly parsed series whose facts are not
  supported.

## Draft question to the Environment Agency

Add one combined draft to the research record, replacing the separate Step 2
CRS draft. **Do not send it.** Sending needs explicit maintainer authorization.
It should ask:

- which coordinate reference systems `lat`/`long` and `easting`/`northing` use
  (from Step 2);
- whether daily values are calculated over a 09:00–09:00 GMT water day, and for
  which products, including daily temperature stamped `00:00`;
- what `dateTime` means on daily minimum and maximum readings;
- the scale of `valid`, `invalid` and `missing`;
- whether `qflag` in the reference and `qcode` in responses are the same field.

## Implementation notes

- **Shared helpers:** use `SeriesMapping`, `reuse_known_series` and
  `ObservationAnnotationTable` from the shared modules named in the guide.
  Do not hand-roll fact signatures or series reuse.
- **Catalogue and research record:** if adopted facts change the packaged
  catalogue, rebuild it from retained inputs. Record new acquisitions and
  findings in a Step 3 section of the research record, and update its handoff
  table.
- **Left to the implementer:** schema field names, code layout, and how many
  stations and which areas the clock-change check uses (at least several EA
  areas).

## Completion evidence

- **Tracker:** update the `uk_ea` note on the provider ports tracker
  ([#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)) to #592.
  Fetch the latest body first and change only that line.
- **Code:** series mappings, physical facts and the annotation schema are on
  `port/uk-ea` through a reviewed pull request.
  - Tests cover adopted and unknown facts, annotations as published strings,
    `Missing` rows with null values, and duplicate `date` values on daily
    extremes.
  - `uv run pytest --logic-only` passes.
  - Controlled verification passes if the catalogue changed.
  - If the pull request changes the packaged catalogue, merge it with a merge
    commit, never a squash, because catalogue provenance pins branch commits.
- **Research record:** has a Step 3 section, the clock-change check, the result
  of the water-day search, the combined EA draft and an updated handoff table.
  Give the archive commit or PR.
- **Provider page:** `docs/providers/uk_ea.md` describes the adopted and
  unknown facts and the daily min/max timestamps.
- **Public record:** #592 has a safe closing summary without original evidence.
