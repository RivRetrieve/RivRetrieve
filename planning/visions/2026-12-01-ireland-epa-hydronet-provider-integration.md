# Ireland EPA HydroNet: provider integration

Establish Step 5 of the `ie_epa` port: the four products retrievable through the
public discovery and retrieval APIs, with each successful download claiming only
the coverage its file supports. Implementation of this vision completes
[#1104](https://github.com/RivRetrieve/RivRetrieve/issues/1104), Step 5 of
[Program #875](https://github.com/RivRetrieve/RivRetrieve/issues/875). Follow
[Step 5 of the provider-port guide](../../docs/maintenance/provider-ports.md#5-provider-integration),
the [Program plan](2026-11-27-ireland-epa-hydronet-porting-plan.md) and the
visions for [Step 3](2026-11-29-ireland-epa-hydronet-series-identity-and-physical-meaning.md)
and [Step 4](2026-11-30-ireland-epa-hydronet-retrieval-behavior.md).

Work on `port/ie-epa` and target it with every pull request for this Effort. Do
not merge provider code into `main`.

## Starting point

`port/ie-epa` at `c2159695` holds, under `src/rivretrieve/_internal/providers/ie_epa/`:

- the Step 2 catalogue, including the packaged `station_sites.json`
  (`station_id` → `site_no`);
- Step 3 series definitions (`series.py`), the clock helper (`clock.py`) and
  annotation schemas (`annotations.py`);
- Step 4 acquisition (`fetch.py`), download validation (`hosted_file.py`),
  provider config and source-fixed window declarations (`config.py`).

The provider is still registered as `CatalogueOnly()` (`declaration.py`). Step 4
code emits no coverage outcomes. The Step 4 summary on
[#1102](https://github.com/RivRetrieve/RivRetrieve/issues/1102) records where the
delivered behavior departs from the Step 4 vision.

## Outcome

- `ie_epa` is declared with `LiveStages`. Compose the fetcher with
  `declaration.bound_fetch(catalogue)`, which binds the `site_no` map.
- A parser reads each validated CSV into the Step 3 series. `stage_15min` yields
  its `relative` and `absolute` variants from one `S/complete_15min` file.
  - Each row's `time_zone` and `facts_id` come from one `clock.label_offsets`
    result.
  - `Quality Code Name` becomes the `quality_code_name` observation annotation.
  - Every `gauge_datum` series, including `stage_daily`, carries the
    `ie_epa.station_datum` series annotation (`station_gauge_datum_unit`, from
    the `#station_gauge_datum_unit` file header).
  - Rows without values are unmeasured slots, never dropped and never failures.
  - Partial-day daily means are kept as published.
- The parser emits coverage outcomes by the rule below.
- `rr` discovery and retrieval return `ie_epa` data, with supported source
  failures isolated per file as Step 4 established.

Request intervals come from each series' fact segments (Step 3 clock rule). The
`Daily`/`Instant` semantics in `ie_epa/config.py` are fallbacks only. The three
segments of a series differ only by clock offset (`+00:00`, `+01:00`, `+02:00`);
they interleave through the year and are not periods of time.

The parser must agree with `hosted_file.py` on what a row is: rows split at `\n`
on the raw bytes, as download validation counts them. An empty data line has no
supported meaning: refuse the file as an unsupported structure rather than drop
the line. Adopting `InterpretedPayload` to avoid decoding the CSV twice is left
to the implementing agent.

`declaration.py` currently promises that importing it does not need
`station_sites.json`. Whether the live-stage declaration binds the map at import
(as `ee_est` loads catalogue facts) or lazily is left to the implementing agent;
keep the module docstring accurate.

## Coverage rule

This rule replaces the rule posted on #1104 and the Step 4 vision's coverage
section.

- **Notation.** Ranges in this vision are half-open. Engine outcome windows
  (`SeriesWindow`) are closed, so an unresolved window starts 1 µs after the
  covered window ends, as `_append_disjoint_unresolved_bounds` does.
- **Dates.** Daily dates are export-label dates. Each daily row is the mean of a
  UTC day, labelled at its start (local 00:00, 01:00 or 02:00 by segment), so the
  label date is the UTC date.
- **Download date.** `retrieved_at` is the download's retrieval time from the
  transport response, read in UTC.
- **Files, not columns.** Coverage is decided per downloaded file. The file's
  last row bounds coverage for every series read from it, whether or not that
  series has a value in that row.

**Daily files (`complete_daymean`, both `S` and `Q`)**

- A successful download covers the requested window up to and including the
  date of the file's last row, whether or not that row holds a value.
- **Recent-days cut.** Every date on or after the day before the download's UTC
  date (`retrieved_at` date − 1) is `unresolved`, whatever the file contains.
  For example, a download on 2026-12-01 leaves 2026-11-30 and 2026-12-01
  unresolved. The outcome's reason says the newest daily values are incomplete
  until the next exports. Rows on those dates are neither returned nor stored,
  and a later request reaching them downloads again.
- Why: the EPA regenerates files about 09:40–13:05 UTC, by region. Before a
  file's regeneration, its newest `Q` row is still the previous day's partial
  mean. In the Step 4 revision round only rows on the regeneration date changed
  (for example, `CAS/34031` `Q` 2026-11-28: 0.715, then 0.671). Users who need
  the latest days can use the 15-minute products; RivRetrieve does not compute
  daily means.
- Stations whose files have stopped updating are cached through their last row.
  No last row is held back for being last.

**15-minute files (`complete_15min`)**

- A successful download covers the requested window up to and including the last
  row's timestamp. There is no recent-days cut.

**Both resolutions**

- Rows without values inside the covered span are unmeasured slots. Timestamps
  with no row inside the covered span are covered, with no observation.
- Requested time after the covered span is `unresolved`, so a later request
  reaching it downloads again. The file cannot distinguish a stopped station from
  data not yet uploaded.
- Requested time before the first row is covered, with no observations.
- A `#Rows;0` file is a successful download that covers nothing. Its parsed
  outcome is `unresolved` for the whole window, never `empty`, so it is never
  served from the store.

**Engine behavior this relies on.** No shared-engine change is expected. The
driver removes rows inside a series' `unresolved` window from the result
(`_exclude_failed_rows_with_annotations` in `driver.py`). The store keeps only
rows inside `success`/`empty` outcome windows. `_validate_parsed_series` requires
an `unresolved` window not to overlap a covered window for the same series and
`facts_id`. Because segments are offset-keyed, an outcome normally lists every
segment's `facts_id`; how to split it is left to the implementing agent. If the
rule cannot be expressed without an engine change, raise it with the maintainer
as its own pull request with the all-provider checks; do not hide it in provider
code. The `covered_bounds` block and `_append_disjoint_unresolved_bounds` in
`at_ehyd/parse.py` show interval coverage with an unresolved remainder;
`co_ideam/parse.py` has a similar helper.

### Test cases

Cases come from real files; tests may be synthetic. Fix `retrieved_at` in every
daily case.

| Case | File | Window | Covered | Unresolved |
|---|---|---|---|---|
| Last row with a value | `14114` `Q` daily, last row 2023-12-21 | 2023-12-01 – 2024-02-01 | 2023-12-01 – 2023-12-22 | from 2023-12-22 |
| Last row without a value | `32004` `Q` daily, last row 2022-11-02 (last value 1980-04-18) | 2022-01-01 – 2023-01-01 | 2022-01-01 – 2022-11-03, all unmeasured | from 2022-11-03 |
| Recent-days cut, newest row (a genuine instance of the next case) | `34031` `Q` daily, last row 2026-11-28, retrieved 2026-11-29 | 2026-11-28 – 2026-11-29 | none | whole window, no rows returned |
| Download before regeneration | daily file whose last row is dated `retrieved_at` − 1 | spans the last row | dates before `retrieved_at` − 1 | from `retrieved_at` − 1; that row not returned |
| Download after regeneration | daily file whose last row is dated `retrieved_at` | spans the last two dates | dates before `retrieved_at` − 1 | from `retrieved_at` − 1; neither row returned |
| Window after the last row | `32004` `Q` daily | 2024-01-01 – 2025-01-01 | none | whole window |
| Window before the first row | `32004` `Q` daily, first row 1950-06-14 | 1940-01-01 – 1950-01-01 | whole window, no observations | none |
| `#Rows;0` | `37016` `Q` daily | 2000-01-01 – 2001-01-01 | none | whole window |
| Window ends before the cut | daily `S` file whose last row is dated `retrieved_at` − 1 | ends at `retrieved_at` − 1 (exclusive) | whole window | none |
| 15-minute last row included | `10048` `S` 15-minute, last row labelled 2026-11-28 12:00 (`+00:00`) | 2026-11-28 – 2026-12-31 | through 12:00 inclusive, both variants | from 12:00 + 1 µs |

Cover both `S` and `Q` daily files in the recent-days cases. Also test that a later request reaching an unresolved date downloads again, and
that the store never holds a row on a date inside the recent-days cut.

## Settled and carried forward

- File choice, whole-file downloads, `404` handling (generic
  `source.http_not_found`), per-file failure isolation and download validation are
  as delivered in Step 4.
- A stored answer does not receive later revisions of older values. Whether the
  EPA revises older values remains an open question with the publisher.
- Client pacing stays at about one request per second.

## Deliverables

- Parser, coverage outcomes and `LiveStages` declaration, with focused tests.
  Extend shared contracts where they apply. Follow the
  [testing guide](../../docs/maintenance/testing.md); use temporary cache and
  store roots.
- **Provider page.** Update `docs/providers/ie_epa.md` only as far as the
  delivered behavior requires:
  - Retrieval is available; remove "Catalogue only" and the "will behave"
    framing.
  - Daily data for the download date and the day before is never returned or
    stored. Use the 15-minute products for the latest readings.
  - Revise the store-reuse paragraph: the changing newest daily row is no longer
    stored. The note that stored older values do not receive later revisions
    stays.
  - The full user guide stays in Step 7.
- Record the revised coverage rule and its rationale in the research record
  (`research/ie-epa-source-access.md` in
  [verification-evidence](https://github.com/RivRetrieve/verification-evidence)).
- Post a safe public summary on #1104. Keep private material out of this
  repository and public issues.

## Boundaries

Step 6 ([#1105](https://github.com/RivRetrieve/RivRetrieve/issues/1105)) owns
verification against genuine retained responses, historical reach, the EStreams
comparison and any longer revision study. Step 7
([#1103](https://github.com/RivRetrieve/RivRetrieve/issues/1103)) owns the full
user guide.

Out of scope:

- Keeping response headers in the shared transport (`TransportResponse` has no
  headers). `Last-Modified` could later replace the fixed two-day cut with each
  file's regeneration date.
- A per-row provisional marker.
- Returning the newest daily values without storing them.

Left to the implementing agent: reason codes and wording, `InterpretedPayload`
adoption, how covered and unresolved spans are split across fact segments,
parser structure and test layout.

Step 5 is complete when `ie_epa` is declared with `LiveStages` and the parser
emits observations, annotations and coverage by this vision. The test cases above
must pass, along with the shared and affected checks. The provider page and
research record must be updated and the public summary posted.
