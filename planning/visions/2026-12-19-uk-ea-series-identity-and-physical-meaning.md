# uk_ea series identity and physical meaning

Establish Step 3 of the `uk_ea` port. Each of the 11 products packaged in
Step 2 should carry only the physical facts that retained evidence supports.
A declared annotation schema keeps EA's per-reading fields as published, and
every other fact stays explicitly unknown, with its evidence state. Unknown
facts do not stop retrieval. They do stop a filter or claim that depends on
them from being satisfied. Verified implementation of this vision completes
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
  (`uk-ea-hydrology-reference`), the data.gov.uk record "Hydrological Open Data"
  (`uk-ea-dgu-hydrological-open-data`), and small readings examples for every
  product family at Felsted, Cosford and Evesham.
- **`uk_ea-catalogue-2026-12-19-v1`:** the full station listing and the measure
  inventories.

Step 2 packaged 11 products (`PRODUCT_SPECS` in `generate_catalogue.py`) and
12,502 station-products on `port/uk-ea`:

| Family | 15-minute instantaneous | Daily |
|---|---|---|
| Discharge (`flow`, `m3/s`) | `discharge_15min_instantaneous` | `discharge_daily_mean`, `discharge_daily_min`, `discharge_daily_max` |
| Stage (`level`, `m`) | `stage_15min_instantaneous` | `stage_daily_min`, `stage_daily_max` |
| Qualified water temperature (`TEMPERATURE`, `°C`) | `water_temperature_15min_instantaneous` | `water_temperature_daily_mean`, `water_temperature_daily_min`, `water_temperature_daily_max` |

In the packaged `physical_facts.parquet`, only `quantity` is `known`. Product
units are set in `products.parquet`, but `PhysicalFacts.source_unit` and every
other fact are `not_established`.

**Scope of this Effort.** Following the `is_imo` Step 3 precedent:

- **In scope:** physical facts per product, series mappings and the observation
  annotation schema, ready for the Step 4/5 parsers to attach.
- **Not in scope:** readings parsing, fetching and outcome mapping, which belong
  to [#586](https://github.com/RivRetrieve/RivRetrieve/issues/586) and
  [#596](https://github.com/RivRetrieve/RivRetrieve/issues/596).
  `declaration.py` stays `CatalogueOnly()`.

## Series identity

- Each station-product is one source series, identified by its measure `@id`,
  as Step 2 packaged it (namespace `uk_ea/measures`).
- No `SourceSeries.variant` is needed:
  - none of the 7,914 in-scope `level` measures carries a `qualifier`, and
    in the 18 December inventory `qualifier` appears only on out-of-scope
    groundwater measures;
  - composite station notations were resolved in Step 2;
  - `observationType` is already part of each measure.
- If a later listing shows a qualifier on an in-scope measure, or two in-scope
  measures for one product at one station, fail the build rather than merge or
  choose between them.

## Facts to establish

Adopt each fact only from a retained original, and cite it on that fact.

| Fact | Products | Value | Evidence |
|---|---|---|---|
| Source unit | all 11 | `m3/s`, `m`, `°C` as published in `unitName` | the measure inventories; the reference defines `unitName`. Give `°C` a `SourceUnitCodeDefinition` if normalization to `degC` needs one. |
| Frequency | all 11 | `PT15M` or `P1D` | `measures.period`, "the period between successive readings, in seconds" |
| Statistic | all 11 | `instantaneous`, `mean`, `min`, `max` | `measures.valueStatistic`, "whether the measured value is an instantaneous reading or a total, mean or maximum over the period". Record the vocabulary mapping `minimum`→`min` and `maximum`→`max`. |
| Temporal support | all 11 | `instantaneous` for 15-minute products; `interval` for daily products | `period` and `valueStatistic`. Use `interval`, not `calendar_day`, and keep it even if a day definition is adopted later. |
| Time zone | all 11, or none | `+00:00` | the data.gov.uk record: "data is recorded in GMT and therefore during British Summer Time (BST) data may appear to be an hour old" |
| Timestamp anchor | none now | `not_established` on all 11 | Only a retained EA statement can set it (see below). |

**Time zone.** Before adopting it:

- Confirm from the retained record that "Hydrological Open Data" describes this
  API's data, not only a real-time feed.
- Check it against data, as the guide requires for provider-wide temporal facts:
  - Retain 15-minute readings that span the spring and autumn clock changes at
    stations in several EA areas, covering flow, level and Qualified
    temperature.
  - GMT data should show no missing hour in spring and no repeated hour in
    autumn.
- Adopt `+00:00` for all 11 products only if both checks pass.
- Otherwise keep `time_zone` `not_established` for every product and record the
  finding.

**Where facts are built.** `generate_catalogue.py` currently gets its facts from
`generic_source_descriptions(base_artifact, None)` (in
`catalogues/source_descriptions.py`). That path rebuilds facts from
`products.parquet` columns:

- it forces `ClippingAxis.CALENDAR_DATE` for every `P1D` product;
- it cannot carry a source unit, a time zone or a `source_silent` datum;
- its citations are per product, not per fact.

Replace it with explicit product-level descriptions:

- use `SeriesMapping` (through `describe_mapped_products` or the `mappings=`
  argument) where shared evidence is enough;
- otherwise build `PhysicalFacts` directly;
- let `_measure_descriptions` attach the descriptions to each measure.

**Clipping.** `SeriesMapping` also defaults `P1D` products to `CALENDAR_DATE`.
Set `ClippingAxis.SOURCE_TIMESTAMP` explicitly for every daily product, and test
it.

## Facts that stay unknown

`SeriesMapping` turns every unset fact into a bare `not_established` fact with no
evidence, and shares one evidence tuple across known facts. Where a fact needs
its own evidence, or an unknown needs a state other than `not_established`,
build `PhysicalFacts` with `EvidenceFact` directly, as `dk_vanda` and `si_arso`
do. Still use `reuse_known_series` and the shared helpers; do not hand-roll fact
signatures or series reuse.

| Fact | Products | State | Reason |
|---|---|---|---|
| `day_definition` | all 8 daily products | `not_established` | no retained EA statement of the day boundary |
| `timestamp_anchor` | all 11 | `not_established` | as above for daily products; EA does not say what the `dateTime` of a 15-minute reading marks |
| `vertical_reference`, `vertical_datum` | the 3 stage products | `source_silent` | evidence: the reference defines `unitName` `m` as "meters with an unspecified datum", and no river-level measure carries `datumType` |

### Water day for flow and level daily products

- **The lead.** EA is understood to calculate daily values over a "water day"
  from 09:00 GMT to 08:59 GMT the next day. A third-party FAQ quoting this could
  not be fetched.
- **The data agrees, but is not a source.** `discharge_daily_mean` readings are
  stamped `09:00`. The ten Felsted `discharge_daily_max` rows in
  `uk-ea-readings-felsted-flow-max-86400-nov` would each fall in a different
  09:00-to-09:00 day, ten days in a row, if that convention applied.
- **Not a source either:** the NRFA 09:00–09:00 GMT convention.
- **Where to look.** Search EA publications for a statement that can be
  retained, such as the
  [hydrometric data feed user manual](https://assets.publishing.service.gov.uk/media/5a7cde67ed915d71e1e4e203/Hydrometric_data_feed_User_Manual_v1.0.pdf),
  and take any find through normal archive intake.
- **If a statement is found.**
  - Adopt `day_definition` only for the five discharge and stage daily products
    it covers.
  - Set `timestamp_anchor` `start` only for `discharge_daily_mean`, and only if
    the statement establishes it.
  - Use the readings as a consistency check.
- **If none is found.** Keep both facts `not_established` and include the
  question in the draft to EA (see below).

### Daily temperature

The three Qualified daily temperature products stay in scope, with
`day_definition` and `timestamp_anchor` `not_established` even if a water-day
statement is found, unless that statement explicitly covers them.

- Their daily means are stamped `00:00`, not `09:00`
  (`uk-ea-readings-evesham-temp-m-86400`).
- 34 of the 41 `water_temperature_daily_mean` measures returned no `latest`
  reading. That is a matter for #586, not a reason to drop them.

## Timestamps and labels

- **Timestamp:** every row keeps EA's `dateTime` as published. Steps 4 and 5
  must not relabel it.
  - On daily minimum and maximum products, `dateTime` varies through the day.
    EA does not say what it marks. Keep it as published, and leave the question
    with EA.
  - This matches the `si_arso` and `at_ehyd` monthly extremes, which also keep
    the source's own timestamps.
- **`date`:** EA's `date` field is kept as published, as an observation
  annotation, for every product.
  - In the retained readings it equals the calendar date of `dateTime`.
  - Two rows can share a `date`, and a `date` can be absent. Felsted
    `discharge_daily_max` has two rows dated `2026-11-01` and none dated
    `2026-11-07`.
- **Nothing derived:** no relabelling to the start of a day, no RivRetrieve
  water-day annotation, and no `label_time` for these products.
- **Provider page:** describe these timestamps as published, without
  explaining what they mean.

## Observation annotations

Declare one observation `AnnotationSchema` with seven fields, as published
strings: `date`, `quality`, `completeness`, `qcode`, `valid`, `invalid` and
`missing`.

- **Observed vocabularies, not closed sets:**
  - `quality`: `Good`, `Estimated`, `Suspect`, `Unchecked`, `Missing`;
  - `completeness`: `Complete`, `Incomplete`;
  - `qcode`: the reference lists values such as `ExtrapolateUpperPart`.

  Never fail on an unseen string.
- **No interpretation:** do not rank quality codes or treat any as preferred.
- **Values:** keep `value` null exactly where EA omits it. Never null a
  published value because of its `quality`.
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
  `full` view. Record in the research record that #586 must request it.
- **No per-row issues:** do not emit per-row informational issues for quality
  codes.

## Requirements recorded for Steps 4 and 5

Record these in the research record handoff for #586 and #596. Their outcome
mapping is decided there.

- **`Missing` readings:** the reference says a reading marked `Missing` carries
  no value. Keep it as a row with a null value and its annotations.
- **Empty windows:** an existing measure with no readings in the window returns
  `HTTP 200` with `items: []`. That differs from a null value.
- **Unknown measures:** a non-existent measure returns `HTTP 404` with "No
  results found".
- **Malformed responses:** raise `UnsupportedSourceStructureError`, or map them
  to `OutcomeStatus.FAILED` with `source.unsupported_structure`.

## Draft question to the Environment Agency

Add one combined draft to the research record, replacing the separate Step 2
CRS draft. **Do not send it.** Sending needs explicit maintainer authorization.
It should ask:

- which coordinate reference systems `lat`/`long` and `easting`/`northing` use
  (from Step 2);
- whether daily values are calculated over a 09:00–09:00 GMT water day, and for
  which products, including daily temperature stamped `00:00`;
- what `dateTime` marks on 15-minute readings and on daily mean, minimum and
  maximum readings;
- the scale of `valid`, `invalid` and `missing`;
- whether `qflag` in the reference and `qcode` in responses are the same field.

## Catalogue

Adopting source unit, frequency, statistic and temporal support changes
`physical_facts.parquet` and `products.parquet`. Rebuild the catalogue from
retained inputs, and run controlled verification on the rebuilt catalogue.
Merge the pull request with a merge commit, never a squash, because catalogue
provenance pins branch commits. Schema field names and code layout are left to
the implementer, as is the choice of stations for the clock-change check,
provided it covers several EA areas.

## Completion evidence

- **Tracker:** on the provider ports tracker
  ([#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)), change the
  `uk_ea` status note to show Step 3 (#592) in progress on `port/uk-ea`.
  Fetch the latest body first and change only that line.
- **Code:** physical facts, series mappings and the annotation schema are on
  `port/uk-ea` through a reviewed pull request.
  - Tests cover:
    - each adopted fact and its evidence;
    - each unknown fact and its state;
    - `SOURCE_TIMESTAMP` clipping on daily products;
    - the seven-field schema.
  - `uv run pytest --logic-only` and controlled verification pass.
- **Research record:**
  - a Step 3 section;
  - the clock-change check and its retained acquisitions;
  - the result of the water-day search;
  - the combined EA draft;
  - the requirements for Steps 4 and 5;
  - an updated handoff table.

  Give the archive commit or PR.
- **Provider page:** `docs/providers/uk_ea.md` describes the adopted and
  unknown facts and the daily timestamps as published.
- **Public record:** #592 has a safe closing summary without original evidence.
