# uk_ea retrieval behavior

Establish Step 4 of the `uk_ea` port: request rules and source acquisition for
the Environment Agency Hydrology API that do not silently lose data. A request
for one station-product over a date range must return every reading EA publishes
in that range, or report plainly why it cannot. Four cases stay distinct:

- a published reading with no value (`quality` `Missing`);
- a window in which an existing measure has no readings;
- a measure that does not exist;
- a request that failed.

Verified implementation of this vision completes
[Effort #586](https://github.com/RivRetrieve/RivRetrieve/issues/586); publishing
the vision alone does not. The port belongs to
[#346](https://github.com/RivRetrieve/RivRetrieve/issues/346), with shared UK
context on [#582](https://github.com/RivRetrieve/RivRetrieve/issues/582).

Follow [Step 4 of the provider-port guide](../../docs/maintenance/provider-ports.md#4-retrieval-behavior),
the [testing guide](../../docs/maintenance/testing.md), the
[evidence guide](../../docs/maintenance/evidence.md) and the earlier `uk_ea`
visions ([Step 1](2026-12-18-uk-ea-source-scope-and-access.md),
[Step 2](2026-12-19-uk-ea-station-catalogue-and-metadata.md),
[Step 3](2026-12-19-uk-ea-series-identity-and-physical-meaning.md)). The
[NRFA retrieval vision](2026-11-16-nrfa-retrieval-behavior.md) is the sibling
precedent for this Effort's shape. Work on `port/uk-ea` and target it with every
pull request for this Effort. Do not merge provider code into `main`; that waits
for final review ([#598](https://github.com/RivRetrieve/RivRetrieve/issues/598)).

The decisions below were confirmed in a `grill-me` discussion of #586 on
20 December 2026.

## Delivery boundary

- **In scope:** working acquisition code for the 11 products, their window
  declarations, focused tests, and retained evidence for each request rule
  adopted.
- **Not in scope:** connecting the stages to `rr.fetch`. That belongs to
  [#596](https://github.com/RivRetrieve/RivRetrieve/issues/596).
  `declaration.py` stays `CatalogueOnly()`, so public observation retrieval
  remains unavailable.
- This Effort still owns the verification and research record of the behaviour
  it introduces. Full integration verification and the provider page belong to
  [#588](https://github.com/RivRetrieve/RivRetrieve/issues/588) and
  [#585](https://github.com/RivRetrieve/RivRetrieve/issues/585).

## Starting point

Continue the private research record `research/uk-ea-source-access.md` in the
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
archive. Do not start another record. Its Step 3 section "Requirements for
Steps 4 and 5" and its handoff table name what this Effort inherits.

On `port/uk-ea` at `20b3e550`:

- `series.py` provides `physical_facts(product_id)` for the 11 products. Every
  product clips on `source_timestamp`; time zone is `+00:00`; the five daily
  discharge and stage products carry the water day `09:00+00:00`, and
  `discharge_daily_mean` alone has a `start` anchor.
- `annotations.py` declares the `uk_ea.readings` schema (seven string fields:
  `date`, `quality`, `completeness`, `qcode`, `valid`, `invalid`, `missing`)
  and `reading_annotation_columns(items)`.
- `declaration.py` is `CatalogueOnly()` with the `uk_ea.hydrology` service
  policy: one request in flight and a 1-second minimum interval. The interval
  is a conservative baseline that #596 may revise; this Effort works within it.
- The catalogue identifies each of the 12,502 station-products by its measure
  `@id`.

Retained evidence so far is in collections `uk_ea-access-2026-12-18-v1`,
`uk_ea-catalogue-2026-12-19-v1` and `uk_ea-series-2026-12-19-v1`. It includes:

- the API reference (`uk-ea-hydrology-reference`);
- a readings-route `200` with `items: []` for an empty window of an existing
  measure (`uk-ea-readings-felsted-flow-i-900-empty-window`);
- a readings-route `200` with `items: []` for a published measure that has no
  readings (`uk-ea-readings-cosford-temp-m-86400`);
- a `404` "No results found" for a measure that does not exist, retained from
  the **measure resource** (`/id/measures/{id}.json`,
  `uk-ea-measure-felsted-level-daily-mean-absent`), not from its readings route.

Catalogue measure `@id` values are `http://` URIs such as
`http://environment.data.gov.uk/hydrology/id/measures/{notation}`. They are
identities, not request routes. Keep the published `@id` as the series
identity, and send requests over `https://environment.data.gov.uk`, the only
origin in the `uk_ea.hydrology` service policy.

## What the source publishes

From the retained API reference, to be rechecked rather than assumed:

- Single-measure readings: `/hydrology/id/measures/{measure}/readings`.
  Multi-measure readings: `/hydrology/data/readings?measure=…&measure=…`.
- Date filters `min-date`, `mineq-date`, `max-date` and `maxeq-date`, plus
  `earliest` and `latest`. The generic filter rules also describe
  `dateTime` filters and advise adding a time zone to them.
- Readings are "returned in sorted order, earliest to latest".
- A default limit of 100,000 rows per call, raised with `_limit`, and a hard
  limit of 2,000,000 rows that "cannot be overridden" and "is subject to review".
  `_offset` paging is documented for list endpoints in general; whether the
  readings endpoints honour it is not established.
- A queued batch API (`/hydrology/data/batch-readings/batch`) for larger
  requests, returning CSV.
- Values "are subject to change after publication" (data.gov.uk record).

## Settled decisions

**Normal API only.** Use the synchronous readings API with `_view=full` and JSON,
within the existing one-request-in-flight policy. Do not use the batch API: it
adds unbounded queue waits, a second format, and possibly stale cached results,
without data the normal API cannot supply. Record it in the research record as
published but unused. Reconsider it only if EA lowers its hard limit so far that
splitting a request by time no longer works.

**One measure per request.** Request readings through the single-measure route.
The aim is that a withdrawn or unknown measure stays distinct from an existing
measure with no readings in the window. The retained `404` comes from the
measure resource, so first establish what the readings route returns for an
unknown measure. If it does not tell the two cases apart, keep the distinction
through another single-measure route, such as the measure resource, or return
to the maintainer if that is not feasible. Never report an unknown measure as
an empty window. Grouping several measures into one `/data/readings` call is a
possible later optimisation, adopted only if evidence shows that a withdrawn
measure and a truncated response can both still be detected. It is not part of
this Effort.

**No catalogue-wide availability check.** All 12,502 station-products stay
`unknown` in the catalogue. Do not probe `earliest`/`latest` for every measure.
Retrieval reports what each request finds. Real coverage dates, if wanted, are a
separate catalogue-refresh issue, not this Effort.

**No unsettled-recent-period rule.** EA publishes recent data late and unevenly:
at Felsted the daily mean ran 3 days past the 15-minute flow, and daily maximum
flow and daily level minimum and maximum ended about 5 weeks before the daily
mean. The engine's general cache behaviour applies unchanged. Cache reuse is
opt-in (the default is `bypass`), and a reused answer may differ from the source
today. Do not declare `max_retention` and do not raise a shared-engine issue for
this. Record the observed lag in the research record so the provider page
(#585) can describe it.

**`valid`, `invalid` and `missing` as strings or integers.** The reference types
them `xsd:int`; every retained response sends strings such as `"9270"`.
`reading_annotation_columns` currently rejects anything but a string. Change it
to accept a JSON integer as well, stored as its exact decimal digits (`9270`
becomes `"9270"`). This changes existing behaviour: update
`tests/test_uk_ea_series.py::test_a_non_string_reading_field_is_an_unsupported_structure`,
which asserts that `{"valid": 9166}` raises. Keep
`test_reading_schema_declares_seven_published_string_fields` passing: it checks
that the `valid` description contains `"xsd:int"` and `"never rescaled"`. Update the module docstring,
the function docstring and the three field descriptions so they say that EA
sends these values as strings and that an integer is stored as its decimal
digits. No genuine integer example exists, so a small synthetic input is the
right test for this rule. Keep rejecting every other type, including floats,
booleans (note that a Python `bool` is an `int`) and nested values, as an unsupported
source structure. The other four fields keep the string-only rule. Never rescale
these values: their scale is unconfirmed and is question 4 in the unsent EA
draft.

## Settled in earlier Steps

Carry these through unchanged:

- Keep `dateTime` as published. Do not relabel it, set `label_time`, or add a
  water-day annotation. Keep `date` as published as an annotation.
- Clip every product on `source_timestamp`.
- Keep a `Missing` reading as a row with a null value and its annotations.
- Never rank quality codes, null a value for its quality, or emit per-row issues
  for them.
- Treat a malformed response as `UnsupportedSourceStructureError`, or map it to
  `OutcomeStatus.FAILED` with `source.unsupported_structure`.

## Resolve during implementation

Establish these from genuine evidence before encoding them, and test each
alongside its implementation. They are engineering choices for the implementing
agent, not open questions for the maintainer.

- **Window rendering and boundaries.** Which filters to use and how their
  bounds behave, using the shared planner's `WindowDeclaration` per product.
  Providers consume rendered bounds without shifting them. Check the edges that
  could lose rows: daily minimum and maximum readings stamped late in the day
  or on the next calendar day, the `date` filter's relation to `dateTime`, and
  whether the engine's default ±2-day fetch padding (`WindowDeclaration.fetch_padding`
  left unset) covers them.
- **Request sizing and truncation.** Chunk sizes that stay well under the row
  limits, and a defensible way to detect a response that reached its limit,
  whether by subdividing the window or, if the readings endpoints honour it, by
  `_offset` paging. A truncated answer must never be reported as complete.
- **Response meanings.** Map each case to an outcome: a `200` with readings, a
  `200` with `items: []`, a `404` "No results found", other HTTP failures, and
  malformed bodies. A `200` alone does not establish a complete answer.
- **Measures with no readings.** A published measure with no readings at all
  returns `200` with `items: []` on the readings route
  (`uk-ea-readings-cosford-temp-m-86400`); 34 of the 41 Qualified daily-mean
  temperature measures returned no `latest` reading on 18 December 2026.
  Report it truthfully per request, without changing catalogue availability.

Use the shared request-planning contracts named in the guide
(`SourceRequestPlanner`, `PlannedObservationRequest`, `WindowSubdivisionSpec`,
`BatchPaginationSpec` and their safety invariants). Independent successful
requests remain usable when another fails, with its identity and reason kept.
Fatal internal contract errors still raise. If evidence shows a required
behaviour cannot be preserved with the shared engine, raise a dedicated
shared-engine issue rather than hiding a rule in provider code. Module layout,
chunk sizes and retry details are left to the implementer, subject to evidence
and project rules.

## Unchanged

The combined question to EA in the research record (CRS, water day for
temperature, the meaning of `dateTime`, the scale of `valid`/`invalid`/`missing`,
`qflag` versus `qcode`) stays unsent; sending needs explicit maintainer
authorization. None of the decisions above depends on its answers.

## Completion evidence

- **Tracker (when work starts):** on the provider ports tracker
  ([#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)), change the
  `uk_ea` status note to show Step 4 (#586) in progress on `port/uk-ea`.
  Fetch the latest body first and change only that line.
- **Code:** acquisition, window declarations and the widened
  `reading_annotation_columns` are on `port/uk-ea` through a reviewed pull
  request, with `declaration.py` still `CatalogueOnly()`.
  - Tests cover, at the simplest sufficient level: boundary loss at window
    edges; detection of a response at its row limit; the distinction between a
    `Missing` row, an empty window, a `404` and a failed request; and string and
    integer forms of `valid`/`invalid`/`missing`, with other types rejected.
  - `uv run pytest --logic-only` and the applicable controlled verification
    pass against reviewed revisions.
- **Evidence:** genuine retained responses support each adopted window rule,
  limit-detection rule and response meaning, taken in through the archive's
  normal intake.
- **Research record:** a Step 4 section with the adopted request rules and
  their evidence, the batch API recorded as unused, the observed publication
  lag for #585, and an updated handoff table for #596. Give the archive commit
  or PR.
- **Public record:** #586 has a safe closing summary without original evidence,
  and a handoff to #596 describing the acquisition contract, its evidence and
  remaining limits.
