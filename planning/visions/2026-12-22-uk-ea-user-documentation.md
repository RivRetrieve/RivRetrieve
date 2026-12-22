# uk_ea user documentation

Finish `docs/providers/uk_ea.md` so that a hydrologist with basic Python can
find an Environment Agency (EA) gauge, retrieve its data and avoid misreading
it, without reconstructing the port's investigation. Retrieval, station
metadata and verification are done; the page is the last piece before final
review.

Verified implementation of this vision completes
[Effort #585](https://github.com/RivRetrieve/RivRetrieve/issues/585);
publishing the vision alone does not. The port belongs to
[#346](https://github.com/RivRetrieve/RivRetrieve/issues/346), with shared UK
context on [#582](https://github.com/RivRetrieve/RivRetrieve/issues/582). The
decisions below were confirmed in a `grill-me` discussion of #585 on
21 and 22 December 2026.

Follow [Step 7 of the provider-port guide](../../docs/maintenance/provider-ports.md#7-user-documentation)
and the [documentation guidelines](../../docs/AGENTS.md).

## Starting point

`port/uk-ea` is at `758c032e`. `uk_ea` serves `rr.find`, `rr.metadata`,
`rr.fetch` and `rr.series` for 11 products at 2,984 stations
([#596](https://github.com/RivRetrieve/RivRetrieve/issues/596)), uses v4
station metadata (the `uk_ea` part of
[#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432)), and was
verified against real EA readings and CAMELS-GB v2
([#588](https://github.com/RivRetrieve/RivRetrieve/issues/588)).

The current page is accurate on series and physical meaning, time, units,
datum and the `uk_ea.readings` annotations; keep that substance. Its series
table (product, frequency, statistic, temporal support, day, timestamp anchor)
is not the shared product table: add the shared "What you can retrieve" table
and keep the day definition and timestamp anchor facts, for example as a
second table in the series section. It still
carries a "port in progress" banner and lacks a worked example, the standard
sections of other provider pages (who publishes, what you can retrieve,
availability, terms and citation, sources) and the findings from #588. There is
no `uk_ea` documentation test.

Provider-specific detail comes from the continuing private record
`research/uk-ea-source-access.md` in
[verification-evidence](https://github.com/RivRetrieve/verification-evidence):
"Publication lag" under Step 4, "Findings users need to know" under Step 6, the
draft questions to the EA under Step 3, and the handoff table. Public summaries
are on #588 and #582. Several dated claims below exist only there; if the archive is unavailable,
report the work as blocked rather than dropping or guessing them. Use what the
page needs; leave station lists, capture
details and the CAMELS-GB comparison report in the archive.

## Settled decisions

### Opening example: find a station, then fetch

EA station identifiers are long codes such as
`bf679fd0-8d8f-4815-a569-ec798d81f324`, so users cannot guess them, and names
can mislead: "Teddington" is on Carrant Brook, while the Thames gauge is
"Teddington Lock".

- Look the station up offline by name and river through `rr.metadata`, then
  fetch daily mean discharge at Felsted (River Chelmer, the identifier above)
  for a short window, showing `quality` and `completeness`.
- Mention that a station can also be found through its published
  `nrfaStationID` (Felsted is `37020`).
- A live run on 21 December 2026 for 1 to 5 January 2020 returned five rows
  stamped `09:00` at `+00:00`, all `Good` and `Complete`, with no issues. Check
  the printed output live again when writing the page, give the check date, and
  say that one successful window does not show continuous coverage.

### One section on irregular data

Put a short section straight after the "What you can retrieve" table (working
title "Gaps, delays and irregular readings"). The observations behind it come
from a short, limited survey, so the advice is general: do not rely on the API
returning a continuous, regular time series. Name the kinds of irregularity a
user can meet:

- recent periods published late, and unevenly between products of the same
  station, with values that EA says are "subject to change after publication";
- products with sparse readings, where an empty window is what EA publishes;
- extra readings between the regular stamps of a series described as
  15-minute, which can repeat a neighbouring value (at `53009` in 1979 to 1981,
  a reading at `23:59:59` repeats the following midnight value);
- daily minimum and maximum readings at varying times of day, whose `date` can
  repeat or be missing.

Add at most two dated examples, marked as from a small check in December 2026
and not typical of all stations. Suitable choices: daily minimum flow with only
about four or five readings a month since mid-2024 at the few stations checked,
and the Felsted recent tail, where on 20 December 2026 daily maximum flow ended
about six weeks before the daily mean.

### EA and NRFA: a factual comparison

Users will ask which of `uk_ea` and `uk_nrfa` to use. Compare them without
recommending either:

- they are separate providers, and RivRetrieve never stitches or equates their
  records;
- NRFA publishes quality-controlled daily data built from the original data of
  the measuring authorities, including the EA, Natural Resources Wales and the
  Scottish Environment Protection Agency;
- NRFA records generally end earlier than EA's (a maintainer statement from
  the discussion; phrase it as a general tendency);
- daily flows from the two can differ for years at a time;
- at gauge `53009`, CAMELS-GB v2 daily flow (taken from NRFA) is dated a day
  earlier than EA's until the end of 1980. Attribute this to CAMELS-GB, because
  NRFA's current data were not checked;
- matching stations: EA publishes `nrfaStationID`, available through
  `rr.metadata(..., extra=True)`.

### Cached-failure limit

[#1483](https://github.com/RivRetrieve/RivRetrieve/issues/1483): after a fetch
with `cache="reuse"` or `cache="refresh"` fails once, the old failure keeps
being reported after the source recovers, although the data are correct. Add a
short note with the workaround (the default `cache="bypass"`, or
`rr.clear_cache("uk_ea")`, which deletes all cached `uk_ea` observations) and a
link to #1483, to be removed when it is fixed.
Fixing #1483 is not part of this work.

### Facts the EA does not state

Say plainly that the EA does not state:

- the coordinate reference system of `lat` and `long` (`crs` is `unknown`);
- whether daily water temperature uses the 09:00 GMT water day (its readings
  are stamped `00:00`);
- what `dateTime` marks, except on daily mean discharge;
- the scale of `valid`, `invalid` and `missing`;
- whether `qcode` in responses is the `qflag` of the API reference.

The questions to the EA drafted in the private record stay unsent. Sending them
is a separate step that needs explicit maintainer approval and does not block
this page; any answer can update the page and catalogue later.

## Constraints

- Use the shared page layout and, for the product table, the exact header from
  Step 7. Keep the `Station metadata` row linking to
  `../station-metadata.md#fields-by-provider` and the `Request policy` row after
  `Credentials`. Keep station-metadata prose short (several-valued names, no
  elevation, unstated coordinate system) and direct readers to
  `rr.metadata_fields("uk_ea")`. Do not repeat RivRetrieve's default request
  settings.
- Explain how a `Missing` reading (a row with a null value), an empty window,
  `no_match` and a failed request differ, and where each appears in
  `result.outcomes`, `rr.series(result)` and `result.issues`. Link general usage
  rather than repeating it.
- Terms and citation as published: Open Government Licence v3 (`OGL 3`) and
  "© Environment Agency copyright and/or database right 2015. All rights
  reserved.", with the year as given. Label any citation RivRetrieve composes as
  a suggested citation.
- No quality ranking or filtering advice, no relabelled timestamps, no derived
  products. Availability stays `unknown`; do not imply that a listed station has
  data for every product or period.
- Remove the banner. Keep `README.md`, `docs/README.md`, `mkdocs.yml`,
  `docs/station-metadata.md` and `docs/request-policies.md` consistent with the
  page.

## Observable completion

- `docs/providers/uk_ea.md` meets the decisions and constraints above, and its
  claims agree with the implemented behaviour and packaged catalogue.
- A documentation test, along the lines of
  `tests/test_uk_nrfa_documentation.py`, runs the page's example offline with
  mocked transport and checks its printed output, and checks the product table,
  counts, annotation fields, terms and index links against the catalogue and
  code.
- `uv run pytest --logic-only`, formatting, lint and type checks pass on the
  merged `port/uk-ea`.
- A safe closing summary on #585 hands over to
  [#598](https://github.com/RivRetrieve/RivRetrieve/issues/598), and the `uk_ea`
  line in the [ports tracker (#870)](https://github.com/RivRetrieve/RivRetrieve/issues/870)
  is current, changing only that line.

## Branches and exclusions

- Work through a reviewed pull request to `port/uk-ea`. Do not merge the port
  into `main`: that waits for Thiago's explicit approval in #598.
- Not included: fixing #1483, sending the questions to the EA, a
  catalogue-wide availability check, and changes to provider code or the
  catalogue. Return to the maintainer if writing the page exposes a mismatch
  between documented and implemented behaviour.

Section wording and order beyond these decisions, the example window and code,
the choice of the two dated examples, the test structure and the Sources list
are left to the implementer.
