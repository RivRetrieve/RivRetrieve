# Ireland EPA HydroNet: user documentation

Turn the interim `docs/providers/ie_epa.md` into the finished user guide for the
`ie_epa` provider. A hydrologist with basic Python knowledge should be able to
learn what they can retrieve, how to read HydroNet stage and timestamps correctly,
and where the data's limits lie, without reconstructing the Step 2–6 research.

This is Step 7, [#1103](https://github.com/RivRetrieve/RivRetrieve/issues/1103), of
[Program #875](https://github.com/RivRetrieve/RivRetrieve/issues/875). Implementing
this vision completes #1103. Publishing it does not. Final review and the merge
into `main` stay with [#1112](https://github.com/RivRetrieve/RivRetrieve/issues/1112).

Follow [Step 7 of the provider-port guide](../../docs/maintenance/provider-ports.md#7-user-documentation),
the [documentation language guidelines](../../docs/AGENTS.md) and the existing
pages in `docs/providers/`. Work on `port/ie-epa` and target it with every pull
request for this Effort. This is documentation work: do not change provider
scope or runtime behaviour. If checking the page exposes an implementation
defect or conflicting source evidence, report it and settle it before
documenting the claim.

## Starting point

- `port/ie-epa` at `7d4b08b1` holds the Step 5 integration
  ([#1182](https://github.com/RivRetrieve/RivRetrieve/pull/1182)) and the Step 6
  verification ([#1187](https://github.com/RivRetrieve/RivRetrieve/pull/1187)).
  The [Step 6 completion record in #1105](https://github.com/RivRetrieve/RivRetrieve/issues/1105)
  summarises the checks and their limits.
- `docs/providers/ie_epa.md` grew during Steps 2–6. Its content was reviewed and
  is accurate for the delivered behaviour, but it says the full guide comes later.
  It does not follow the shared layout: no "Who measures, and who publishes", no
  "What you can retrieve" table with the shared header, no worked example and no
  "Sources" section.
- The page is already linked from `README.md`, `docs/README.md` and `mkdocs.yml`.
  It is missing from the fields-by-provider table in `docs/station-metadata.md`.
  There is no `tests/test_ie_epa_documentation.py`.
- `ie_opw` is on `main` ([#1148](https://github.com/RivRetrieve/RivRetrieve/pull/1148)),
  but `port/ie-epa` is about 205 commits behind `main` and lacks it. Both
  `ie_epa.md` and `main`'s `ie_opw.md` describe the other provider as "still in
  development". Alignment with `main` is out of scope here (see below).
- The packaged descriptor has `license = "CC BY 4.0"` and `citation = null`.

## Decisions

### Document the current branch; align with `main` later

Write and verify the page against `port/ie-epa` as it stands. Do not merge
`main` into it under this Effort. That merge is a provider migration, not a
documentation task: `main` requires catalogue format 3 (`ie_epa` packages
format 2), lazy provider declarations and service policies.
[#1189](https://github.com/RivRetrieve/RivRetrieve/issues/1189) owns the
alignment after this Effort and before Step 8 review. It reruns the
documentation test from this Effort, links the shared gauges between
`ie_epa.md` and `ie_opw.md`, removes the "still in development" wording from
both pages and updates provider counts.

Until then, keep describing `ie_opw` as a separate provider without linking a
page the branch does not have. Keep the heading "Shared gauges with ie_opw"
(anchor `#shared-gauges-with-ie_opw`), because this page links to that anchor
and #1189 will link to it from `ie_opw.md`.

### Reorganise and condense

Rebuild the page in the shared layout used by the other provider pages: summary
table, practical example, "Who measures, and who publishes", "What you can
retrieve", the `ie_epa`-specific sections, time and data status, "Terms and
citation", and "Sources". Grep the other pages for the headings and table shapes
before choosing them. The "What you can retrieve" table uses exactly:

```
| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
```

The 15-minute products have unknown frequency; fill the column as other pages
handle unknowns rather than changing the table.

Keep every fact that changes how users interpret or use the data, and keep the
qualifications that limit a claim (for example, that other quality codes may
appear). Drop the evidence method: sample sizes, census mechanics, the regeneration
window's timing and the archive-rejection internals. That detail already lives
in the private research record. Simplifying must not weaken a claim or remove an
unknown.

The condensed page must still explain:

- **Scope:** the 385 EPA river and stream gauges and how they were chosen; the
  exclusion of lakes, reservoirs, springs, spot-gauging-only stations and
  stations run by other bodies; `station_id` as published; unknown coordinate CRS.
- **Products:** `stage_daily`, `stage_15min`, `discharge_daily` and
  `discharge_15min`, named after the HydroNet file rather than a guaranteed
  cadence.
- **Stage:** the `relative` and `absolute` variants of `stage_15min` and how to
  pick them; datum steps over a station's history; why `vertical_reference` and
  `vertical_datum` are unknown for `absolute` and `stage_daily`; `stage_daily`
  mixing datums; the `station_gauge_datum_unit` annotation; not treating
  `ie_epa` absolute stage as equivalent to `ie_opw` stage.
- **Time:** published clock-time labels with fixed offsets under historical UK
  rules, including `+02:00`; the repeated autumn hour and its limits in sparse
  early records; `rr.to_utc`; request windows in clock labels.
- **Daily values:** means over the GMT day and their label hours; date requests;
  partial-day discharge means published as is.
- **15-minute files:** chart-digitised, irregular early spacing, so frequency is
  unknown and `frequency="PT15M"` does not select them.
- **Quality codes and missing values:** codes kept as written in
  `quality_code_name`, not ranked; codes without a published FAQ meaning;
  empty values as unmeasured slots; negative stage kept.
- **Downloads and updates:** whole-file downloads; the newest two daily dates
  withheld; re-download for periods past the last row; revisions and removed
  older values; stored results not updated by later revisions; trailing empty
  rows and `#Rows;0` files; per-file success and failure.
- **Availability:** `available` or `unknown`, never `unavailable`; unknown pairs
  still requested; `DATA_AVAILABLE` not used.
- **Station metadata**, linking the shared explanation.
- **Terms:** CC BY 4.0 and the HydroNet disclaimer and FAQ conditions, including
  passing those conditions on with the data. There is no packaged citation
  string; do not invent one as an agency requirement.

Leave out the store-reuse limitation from Step 6 (a request ending at the last
label of a stopped 15-minute file in summer time downloads again). No value is
wrong, and it is a shared-engine matter.

### Two examples

1. **Main example, near the top:** daily discharge over a fixed historical period
   at one station, with checked output and an explanation of what the reader
   should notice.
2. **Second short example:** 15-minute stage around an autumn clock change,
   showing the `relative` and `absolute` variants, the `+01:00` and `+00:00`
   copies of the repeated hour, and how `rr.to_utc` separates them. State that
   it downloads the whole multi-MB `S/complete_15min.zip`.

Choose stations and periods from the Step 6 evidence whose values did not
change between snapshots, so the output is stable. A successful example is not
proof of continuous coverage.

### Verification on the page

Follow the convention of the other pages. End "Sources" with the snapshot date,
the date the examples were checked, the no-continuous-coverage caveat, and one
sentence naming the IHRN v2 and EStreams comparisons retained in the
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme).
Publish no comparison figures. EStreams v1.0 is now CC BY-NC, so none of its
numbers appear. The revisions paragraph stays in the page body, because it is a
fact users need when reading the data.

## Other changes

- Add `ie_epa` to the fields-by-provider table in `docs/station-metadata.md`
  with `docs/scripts/metadata_fields.py --write`, and add its terms to the data
  rights notes there.
- Check that `docs/README.md`, `mkdocs.yml` and the README provider table still
  describe `ie_epa` correctly on this branch.

## Evidence of completion

- `tests/test_ie_epa_documentation.py`, following the `ee_est` documentation
  test, checks:
  - offline discovery claims and catalogue counts;
  - the retrieval table against the packaged products;
  - no em dashes in the page or this vision;
  - the exact example output, replayed from the genuine HydroNet files captured
    in the live example runs.
- Both examples run through the public API against live HydroNet with isolated
  cache and store directories. Retain those captures and the evidence through
  the existing private archive process, and show only output actually checked.
  Missing evidence blocks completion; do not fabricate example output.
- The strict MkDocs build and link checks pass, as do the repository checks for
  the changed surface.
- The page agrees with the delivered behaviour on `port/ie-epa`.

The prepared EPA questions stay unsent. Contacting the EPA needs maintainer
authorisation.
