# Ireland EPA HydroNet: retrieval behavior

Establish Step 4 of the `ie_epa` port: an acquisition contract and tested
acquisition code that fetch the settled scope without silently losing data.
Values, rows without values, absent rows and failed requests stay distinct, and
a successful download claims only the coverage it supports. Implementation of
this vision completes
[#1102](https://github.com/RivRetrieve/RivRetrieve/issues/1102), Step 4 of
[Program #875](https://github.com/RivRetrieve/RivRetrieve/issues/875). Follow
[Step 4 of the provider-port guide](../../docs/maintenance/provider-ports.md#4-retrieval-behavior),
the [Program plan](2026-11-27-ireland-epa-hydronet-porting-plan.md) and the
visions for [Step 1](2026-11-27-ireland-epa-hydronet-source-scope-and-access.md),
[Step 2](2026-11-28-ireland-epa-hydronet-station-catalogue-and-metadata.md) and
[Step 3](2026-11-29-ireland-epa-hydronet-series-identity-and-physical-meaning.md).

Work on `port/ie-epa` and target it with every pull request for this Effort. Do
not merge provider code into `main`.

## Starting point

`port/ie-epa` at `9260fbc9` holds the Step 2 catalogue and the Step 3 series
definitions, clock helper and annotations under
`src/rivretrieve/_internal/providers/ie_epa/`. The provider is registered as
`CatalogueOnly()` and stays so throughout this Effort.

From earlier Steps:

- 385 EPA-run river and stream stations; products `stage_daily`, `stage_15min`
  (two variants from one file), `discharge_daily` and `discharge_15min`.
- Catalogue availability comes from each station's file list: listed
  `complete_daymean.zip` or `complete_15min.zip` files are `available`;
  unlisted ones are `unknown` and remain selectable. Rolling-file listings
  (`1year_daymean`, `3_months`) are native facts only. `site_no`, the regional
  folder, is kept because paths need it.
- Rows without values are unmeasured slots. Partial-day daily means are kept as
  published. Timestamps are clock labels with explicit per-row offsets; each
  series has `+00:00`, `+01:00` and `+02:00` fact segments, which fit the
  current engine. (The Step 3 vision expected two segments; its implementation
  added `+02:00` for 1940s double summer time. See `ie_epa/clock.py`.)

## Source facts

Established from the Step 3 captures (2026-11-29, collection
`ie_epa-series-meaning-2026-11-29-v1`) and live requests on 2026-11-30. Record
them in the research record and recapture what the record needs.

- Each product is one static `.zip` at
  `https://epawebapp.epa.ie/Hydronet/output/internet/stations/{site_no}/{station_no}/{S|Q}/{file}.zip`.
  There are no query parameters, date selectors, pagination or response caps,
  and no published request limit. `complete_15min` is up to about 10 MB zipped
  (median 2.9 MB over 70 sampled files).
- The rolling files hold nothing the full-history files lack.
  `1year_daymean` equals `complete_daymean` on 80,766 of 80,768 overlapping
  valued days, and `3_months` matched `complete_15min` at every overlapping
  timestamp checked. Every difference traced to files regenerated at different
  times; in one case (`DUB/15021` `S`) the full-history file was ahead.
- Files are regenerated about daily, roughly 11:00–13:00 UTC, each station on
  its own schedule. `Last-Modified` reflects regeneration, not data change.
- The newest daily row is an `Unchecked` partial-day mean that changes at the
  next regeneration (`CAS/34031` `Q` 2026-11-28: 0.715, later 0.671).
- An unlisted file and an unknown station both return `404` with an HTML body
  (`ATH/25046/Q/complete_daymean.zip`, `ATH/99999/S/complete_daymean.zip`).
- Of 746 sampled full-history files, 282 end in a row with a value, 422 end in
  rows without values, 36 have rows but no values and 6 are `#Rows;0`. For
  example, `CAS/32004` `Q/complete_daymean` has its last value on 1980-04-18
  and 15,538 later daily rows without values, up to 2022-11-02.
- Every sampled file has exactly one CSV member named `<file>.csv`, and `#Rows`
  equals its data rows.

## Settled contract

### File choice

Retrieve only `complete_daymean.zip` and `complete_15min.zip`. Never retrieve
`1year_daymean` or `3_months`, and never splice them onto full-history data.
Every request window downloads the whole file; the shared engine clips it.
`stage_15min`'s two variants come from one `S/complete_15min` download. A
rolling-file optimisation for recent windows may be considered later; it is
not part of this Effort.

### Requests for `unknown` station-products

Request the file anyway. Do not fetch the station file list before data
requests.

- A `404` for a file the catalogue does not list is a failure for that series,
  with a reason saying the source does not list the file. It never becomes a
  covered empty answer.
- A `404` for a file the catalogue lists is also a failure, with a distinct
  "listed but missing" reason.
- If the EPA later publishes the file, the request returns its data without a
  catalogue rebuild.

### Coverage

A successful full-history download covers the requested window up to and
including the file's last row, whether or not that row holds a value. A daily
last row covers its whole date.

- Rows without values inside that span are unmeasured slots. Timestamps with no
  row inside that span are covered and have no observation.
- Requested time after the last row stays unresolved, so later requests reaching
  it download again.
- A `#Rows;0` file is a successful empty answer that covers nothing, so it is
  never served from the store.

The EPA's "complete" label is accepted for the past; nothing is claimed about
data not yet uploaded. `at_ehyd` shows interval coverage with an unresolved
remainder: the `covered_bounds` block and `_append_disjoint_unresolved_bounds`
in `src/rivretrieve/_internal/providers/at_ehyd/parse.py`. Its bounds come from
the published export period; ours come from the file's last row. Emitting
coverage outcomes is Step 5's parser work. Step 4 records the rule and its test
cases (last row with and without a value, a window after the last row, a window
before the first row, and `#Rows;0`) in the research record and on #1104; Step 4
code does not emit outcomes.

### Failures

Each file fails independently: a failed `S` file does not block `Q`, and daily
and 15-minute files are independent. A failure of the shared `S/complete_15min`
download fails both `stage_15min` variants. A corrupt or truncated zip, a member other
than one `<file>.csv`, or a `#Rows` count that differs from the data rows is a
failure for that series, never a silent drop. Retry policy is left to the
implementing agent, within shared transport mechanics.

### Request limits

The source states no limit. Keep client pacing at about one request per second,
as in Steps 1–3.

## Deliverables

- **Acquisition code with tests**: URL construction from `site_no`; one shared
  `S/complete_15min` download for both stage variants; per-series `404`
  classification as above; and download-time validation of the zip member and
  `#Rows`. In Step 4, validate and hand plain bytes to parsing.
  `InterpretedPayload` (`src/rivretrieve/_internal/engine.py`) wraps parsed
  series, so Step 5 may adopt it once the parser exists, to avoid decoding the
  CSV twice. The fetcher reads `site_no` and listed-file facts from the
  catalogue, as the `ar_ina`, `fi_syke` and `ee_est` fetchers read catalogue
  facts. Declare a source-fixed window as `at_ehyd/config.py` does.
- **Shared engine.** State in the research record and pull request whether any
  shared-engine change is needed. None is expected. If one is, raise it with the
  maintainer as its own pull request with the all-provider checks; do not hide
  it in provider code.
- **Revision evidence.** Recapture a fixed set of about 20 stations across
  regions, active and inactive, through the archive's intake process, then
  again at least 24 hours later. Confirm daily regeneration and record which
  rows changed. Unless the captures show older values changing, record their
  revision as an open unknown, with a prepared, unsent question for the EPA. Sending it needs maintainer
  authorisation.
- **Research record.** Continue `research/ie-epa-source-access.md` in
  [verification-evidence](https://github.com/RivRetrieve/verification-evidence);
  do not start another. Record the facts and decisions above, the evidence for
  each, and any corrections to #875.
- **Provider page.** Update `docs/providers/ie_epa.md`: whole-file downloads and
  their sizes; daily regeneration and the changing partial day; that store
  reuse returns the saved answer, which may differ from the source today; how
  `unknown` station-products behave; and empty files.
- Post a safe public summary on #1102. Keep private material out of this
  repository and public issues.

## Boundaries

Step 5 ([#1104](https://github.com/RivRetrieve/RivRetrieve/issues/1104)) owns
the CSV parser, applying the Step 3 clock rule, emitting coverage outcomes, the
`LiveStages` declaration and end-to-end retrieval. Step 6
([#1105](https://github.com/RivRetrieve/RivRetrieve/issues/1105)) owns
verification of the complete integration and any longer revision study. Step 7
([#1103](https://github.com/RivRetrieve/RivRetrieve/issues/1103)) owns the full
user guide.

Left to the implementing agent: window declaration details, issue reason codes
and wording, retry behaviour, validation details beyond those above, the
revision-capture stations and timing, and test layout (synthetic tests plus
retained genuine evidence).

Step 4 is complete when the acquisition code and its tests implement the
acquisition parts of this contract (file choice, `404` handling, failures and
download validation); the coverage rule and its test cases are recorded; the
shared checks pass; the revision captures are retained; the shared-engine
statement, provider-page update and public summary are done; and the research
record supports every adopted fact and records the remaining unknowns.
