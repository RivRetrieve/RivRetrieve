# uk_ea verification

Show that `rr.fetch` returns what the Environment Agency (EA) publishes for all
11 `uk_ea` products: the right station, time, value, unit and annotations. The
provider is built and its rules are tested, but most products have only been
exercised through the public API with synthetic responses, and nothing has been
compared with an outside dataset. This Effort supplies that evidence and states
what remains unproven. Provider code should change only if a check finds a fault.

Verified implementation of this vision completes
[Effort #588](https://github.com/RivRetrieve/RivRetrieve/issues/588); publishing
the vision alone does not. The port belongs to
[#346](https://github.com/RivRetrieve/RivRetrieve/issues/346), with shared UK
context on [#582](https://github.com/RivRetrieve/RivRetrieve/issues/582). The
decisions below were confirmed in a `grill-me` discussion of #588 on
21 December 2026.

Follow [Step 6 of the provider-port guide](../../docs/maintenance/provider-ports.md#6-verification),
the [testing guide](../../docs/maintenance/testing.md) and the
[evidence guide](../../docs/maintenance/evidence.md).

## Starting point

`port/uk-ea` is at `83ed9917` and contains `main` as of 21 December 2026. It uses
v4 station metadata, and its source-independent suite and the controlled
`uk_ea` tests pass there. The continuing private record is
`research/uk-ea-source-access.md` in
[verification-evidence](https://github.com/RivRetrieve/verification-evidence).

What the current evidence covers:

- `tests/test_uk_ea_retrieval_evidence.py` replays real EA responses through
  `rr.fetch` for 15-minute flow, daily mean flow and daily maximum flow.
- Daily mean temperature has only a real empty response on that path.
- The other seven products (daily minimum flow, all three river level products,
  and 15-minute, daily minimum and daily maximum temperature) have only
  synthetic input on that path. So does a `Missing` reading: the real one is
  replayed through the planner, because the capture is shorter than the engine's
  padding.
- GMT timestamps were checked across three clock changes in Step 3. That does not
  need repeating.

## Settled decisions

### New EA capture

- Capture real EA responses for all 11 products, from several stations across
  England, and replay them through `rr.fetch`. Compare identities, timestamps,
  values and annotations with the retained bodies.
- Include at least one real `Missing` reading, and a window near the start of a
  long-running station's record. EA's `earliest` query gives each measure's first
  reading. A live query on 21 December 2026 gave 1 May 1970 for daily mean flow at
  Felsted; that response was not retained, so capture it again if it is used.
- The engine pads each public request by 2 days on either side. Choose capture
  windows that match padded requests; do not change `fetch_padding`.
- Send one request at a time, at least a second apart, without personal details
  in request headers. Store the capture as a new collection in the private
  archive, never in this repository.
- Many temperature measures publish no readings. On 18 December 2026 only 7 of the
  41 daily mean measures had any; the private record names them. Before
  reporting that a temperature product has no readings, check all 41 of its
  measures. This bounded check is not the catalogue-wide one excluded below. Never
  substitute synthetic data for a missing real reading.

### Comparison with CAMELS-GB

Use CAMELS-GB v2 (dataset
[10.5285/9a46d428-958f-4ac1-86eb-94eee70c0955](https://doi.org/10.5285/9a46d428-958f-4ac1-86eb-94eee70c0955),
described in [Coxon et al., 2026](https://doi.org/10.5194/essd-18-4345-2026),
Open Government Licence). The maintainer's copy is at
`~/data/camels_datasets/CAMELS-GB_2`. The NRFA port used the earlier version. Keep
the dataset out of both repositories, and record its version, DOI, licence and the
hashes of the files used.

Draw 10 gauges at random, with a recorded seed, from those that EA's published
`nrfaStationID` links to an EA flow station. Check names and locations. In the
packaged catalogue 413 of the 671 CAMELS-GB gauges qualify; all have daily and
hourly flow values, and 323 have both hourly level values and an EA 15-minute
level series. Use the same 10 gauges throughout. If a drawn gauge has no overlap,
report the shortfall rather than replacing it.

| Comparison | Period | Status |
|---|---|---|
| EA daily mean flow with CAMELS-GB daily flow | full overlap, up to 1970–2022 | mandatory |
| EA 15-minute flow, averaged over the 09:00–09:00 GMT water day, with EA daily mean flow | one shared year | supporting |
| EA 15-minute flow and level, averaged by hour, with CAMELS-GB hourly flow and level | the same year | supporting |

- CAMELS-GB hourly values are in UTC and average the previous hour: the value at
  10:00 is the mean of the readings at 09:15, 09:30, 09:45 and 10:00. EA's daily
  mean differs: it averages the readings from 09:00 up to, but not including, 09:00
  the next day, and is stamped at the 09:00 start.
- CAMELS-GB flags suspect hourly values instead of removing them. Report the flags,
  and EA's `quality`, beside differences; do not filter on them.
- Retain the EA responses behind the comparison in the private archive, because EA
  revises values. If any are left out, the report must say so.
- Averages exist only for these checks. They never become products.
- Retrieve EA data through the public API. Do not shift, filter or fit values to
  improve agreement. Trying other time offsets is fine as a labelled diagnostic.
- Count a gauge only where real values overlap in that comparison. Report the
  others separately, including gauges without level.
- Plot hydrographs with gaps preserved, and investigate meaningful differences.
- No earlier port has compared readings with an hourly benchmark. If a
  supporting comparison cannot be interpreted, report why; that does not
  block #588.

**What agreement can show.** These comparisons test retrieval, units and
timing, not EA's measurement accuracy. CAMELS-GB daily flow is NRFA data
downloaded on 7 January 2025, and NRFA includes EA-supplied flow. Its hourly
level comes mainly from the same EA Hydrology service, and its hourly flow from
UK-Flow15, which draws on the measuring authorities. Later EA revisions can cause
real differences. CAMELS-GB describes level as "metres above river bed", while EA
gives metres with an unspecified datum. A constant offset is therefore something
to report, not to correct, and is no basis for claiming a datum.

### Faults and limits

- Fix any fault found in `uk_ea` before #588 closes, with a test that would have
  caught it.
- [#1483](https://github.com/RivRetrieve/RivRetrieve/issues/1483) (a cached fetch
  keeps reporting an old failure after the source recovers) does not block this
  Effort. It is shared-engine behaviour; the data are correct. Record it as a
  known limit.
- Decisions from Steps 1 to 5 stand: no quality filtering or ranking, no
  relabelled timestamps, no derived products, no stitching with `uk_nrfa`.
  Availability stays `unknown`, and the questions drafted for EA stay unsent.

## Observable completion

- Each of the 11 products has a real reading replayed through `rr.fetch` in the
  recorded tests, or a documented reason why EA offers none.
- A real `Missing` reading arrives as a null row with its annotations, and a real
  window near the start of a long record is retrieved. The earliest reading of
  each compared series at the 10 gauges is recorded.
- The mandatory comparison is reported for the 10 gauges, and both supporting
  comparisons are reported or their failure explained. The report gives the
  selection, method, figures, findings and limits, and lives with the archive's
  other comparison reports.
- `uv run pytest --logic-only`, formatting, lint and type checks pass, as does
  controlled verification of the `uk_ea` catalogue, series, retrieval and public
  tests and the `uk_ea` case of the all-provider catalogue rebuild. They pass
  again on the merged `port/uk-ea` with a merged archive revision. Missing
  mandatory evidence is a blocker, not a pass.
- The private record has a Step 6 section and an updated handoff table. Safe
  findings that matter to other providers go on #582.
- The `uk_ea` line in the
  [ports tracker (#870)](https://github.com/RivRetrieve/RivRetrieve/issues/870) is
  current, changing only that line. A safe closing summary on #588 hands over to
  [#585](https://github.com/RivRetrieve/RivRetrieve/issues/585), including findings
  users need to know.

## Branches and exclusions

- Work through reviewed pull requests to `port/uk-ea`, and to the archive's
  `main`. Do not merge the port into `main`: that waits for Thiago's explicit
  approval in [#598](https://github.com/RivRetrieve/RivRetrieve/issues/598).
- Keep merge history; do not squash if a fix rebuilds the catalogue, because its
  provenance refers to branch commits.
- Not included: the full provider page (#585), a catalogue-wide availability
  check, fixing #1483, and the other ports in
  [#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432).

The seed, shared year, stations, capture windows, agreement measures, test
layout and figure design are left to the implementer. Return to the maintainer if
evidence would narrow the supported scope or reopen a settled decision.
