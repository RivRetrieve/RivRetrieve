# Ireland EPA HydroNet: alignment with `main`

Bring `port/ie-epa` up to date with `main` and adapt the `ie_epa` provider to
`main`'s current contracts, so the Step 8 reviewer sees the provider as it will
actually run after merging. A clean merge and passing provider tests are not
enough: since the port branched, `main` has changed how providers declare
themselves, request data and package catalogues, and `main` rejects `ie_epa`
as it stands.

This is [#1189](https://github.com/RivRetrieve/RivRetrieve/issues/1189), part of
[Program #875](https://github.com/RivRetrieve/RivRetrieve/issues/875). It comes
after Step 7 ([#1103](https://github.com/RivRetrieve/RivRetrieve/issues/1103),
done in [#1190](https://github.com/RivRetrieve/RivRetrieve/pull/1190)) and before
the Step 8 final review ([#1112](https://github.com/RivRetrieve/RivRetrieve/issues/1112)).
Implementing this vision completes #1189. Publishing it does not. The merge of
`port/ie-epa` into `main` stays with #1112.

Follow "keeping the port aligned with `main`" in `main`'s
[provider-port guide](https://github.com/RivRetrieve/RivRetrieve/blob/main/docs/maintenance/provider-ports.md#use-a-dedicated-port-branch),
together with its Step 2 (catalogue), Step 4–5 (retrieval and integration) and
Step 6 (verification) sections as they read on `main`.

## Starting point

These facts were established on 2026-12-01 against `main` at `0de91ed0`
(merge-base `0382dd8c`, about 205 commits behind). Recheck them against the
`main` you merge; `main` may have moved.

- `ie_epa` packages a format 2 catalogue, declares eager live stages
  (`LiveStages(stages=_Stages)`) with a plain `fetch` stage, and has no service
  policy. Its declaration verifies the packaged `station_sites.json` (each
  station's HydroNet regional folder) against its `croissant.json` digest.
- `main` now requires, and its tests enforce:
  - catalogue format 3 (`format.json` with `provenance_sha256`, columnar
    parquets, `provider.json` licence and citation equal to
    `verified_catalogue_terms`);
  - declarations that import no `fetch`, `parse` or `config` module when
    `rivretrieve` is imported;
  - a non-empty `service_policies` for every provider that is not
    catalogue-only, covered by `rr.policy()`;
  - a `request_planner` (`SourceRequestPlanner`) instead of a `fetch` stage
    ("legacy stages.fetch is not allowed").
- Useful patterns on `main`:
  - `ie_opw` went through the same alignment (commits `e6cd1b1a`, `2e24cd79`,
    `a715a34e`): request planner, service policy, lazy stages, v3 catalogue.
    `ie_opw/fetch.py` and `ie_opw/declaration.py` are the closest templates.
  - `it_arpae` packages an extra file (`station_codes.json`) through the
    catalogue metadata and verifies its digest inside a lazy stages loader,
    which is the model for `station_sites.json`.
- Annotation schemas, `ParsedSeries`, the `parse(payload, config)` call and
  `SharedParseProvider` are unchanged on `main`; nothing to adapt there.
- A trial merge (`git merge-tree`) conflicts in 21 files. All are enrollment
  lists, counts, generated tables or docs, not provider logic. Some
  hard-coded counts break without conflicting, for example `builtin_count` and
  `covered_providers` in the lazy-pushdown and service-policy tests, the
  all-packaged-catalogues v3 test, and the provider and country counts in
  `docs/catalogue-provenance.md`.

## Decisions

### One alignment pull request

Do the whole alignment in one pull request into `port/ie-epa`: merge `main`,
make every adaptation below, rebuild the catalogue, update the docs and rerun
the verification. Do not split off the request-planner migration; without it
the merged branch cannot pass `main`'s tests.

Merge `main` with a merge commit, and land the pull request with a merge commit,
never a squash. The rebuilt catalogue's provenance pins branch commits, and a
squash would orphan them.

### Required adaptations

1. **Catalogue format 3.** Rebuild through the shared publication path with new
   provenance pins. Keep `station_sites.json` as a packaged, digest-verified
   file. `provider.json`'s licence and citation must match
   `verified_catalogue_terms` (currently `CC BY 4.0`, no citation).
2. **Lazy declaration.** Use `LiveStages(stages_loader=...)`. Load and verify
   `station_sites.json` inside the loader, not at import.
3. **Service policy.** Declare one `PublisherServicePolicy` for HydroNet at
   `https://epawebapp.epa.ie`, covering observations. HydroNet publishes no
   rate limit; use a conservative operating recommendation like `ie_opw`'s
   (one request per second, one in flight) unless evidence supports otherwise.
4. **Request planner.** Replace the `fetch` stage with an `ie_epa` request
   planner. Requests stay one whole file per station and product; both
   `stage_15min` variants (`relative` and `absolute`) still come from a single
   download of `S/complete_15min.zip`. Rewrite the `ie_epa` tests that call
   `fetch` or `bound_fetch` directly.

### A bad HydroNet file is never cached

Today `fetch` validates each downloaded zip before parsing, so a corrupt
archive or a row-count mismatch is refused before it reaches the store and
reported as a source failure (`source.corrupt_archive`,
`source.row_count_mismatch`). The planner path has no equivalent pre-parse
step; `parse` repeats the check but raises a different error.

After the migration, a bad file must still never be cached, and the request
must still fail as a source failure with no values returned. If the engine
forces different issue codes, accept them and update the tests and
`docs/providers/ie_epa.md` to match. If the planner contract cannot keep bad
files out of the store, stop and report it as a shared-engine gap; do not
accept caching them.

### Verification to rerun

The migration changes how data is acquired, not what it means. Rerun:

- every Step 6 code check on the merged branch: the genuine-capture replays,
  the #1104 store-reuse regression, `cache_status` / `audit_cache` and the
  bundle round trip, the shared contracts `ie_epa` is enrolled in (including
  lazy imports, columnar pushdown and service policies), and the
  all-provider catalogue origin certification;
- the Step 7 documentation test, `tests/test_ie_epa_documentation.py`;
- the controlled verification in the private
  [verification-evidence](https://github.com/RivRetrieve/verification-evidence)
  archive at the exact new reviewed revisions, recorded through its existing
  process;
- one fresh live download per product through the new planner, with an
  isolated store.

Do not repeat the IHRN, EStreams, 15-minute-against-daily or historical-reach
comparisons unless a replay shows any change in returned values. If one does,
investigate before proceeding.

### Documentation

- Link the shared gauges `10047`–`10050` between `docs/providers/ie_epa.md`
  ("Shared gauges with ie_opw") and `docs/providers/ie_opw.md` ("Shared gauges
  with ie_epa"), and remove "still in development" from both pages.
- `README.md`: add the Ireland / EPA / `ie_epa` row with its station count and
  change the totals to thirty providers in twenty-eight countries (Ireland is
  already counted through `ie_opw`). Keep `docs/README.md`, `mkdocs.yml`,
  `docs/catalogue-provenance.md` and the generated reference tables consistent.
- Add `"ie_epa": "IRL"` to `docs/scripts/coverage_map.py` and regenerate
  `docs/assets/coverage-map.png`.
- Update the `ie_epa` entry in the provider ports tracker
  ([#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)) following the
  guide's tracker rules.

## Success looks like

- `port/ie-epa` contains `main` through a merge commit, and the full test suite
  passes there, including every shared contract `ie_epa` is enrolled in.
- `ie_epa` packages a format 3 catalogue with fresh provenance pins, declares
  lazy stages, a HydroNet service policy and a request planner.
- Replays of the retained genuine captures return the same values as before.
- A corrupt or inconsistent HydroNet file fails as a source failure and is not
  cached.
- Live downloads succeed for each product through the new planner.
- The two Irish provider pages link each other, and README counts and the
  coverage map include `ie_epa`.

## Out of scope

- Fixing the Step 6 store-reuse limitation for stopped 15-minute files, which
  needs a shared-engine change. Only check that the page still describes it
  correctly after the merge.
- Sending the prepared EPA questions.
- Assigning or starting the Step 8 review (#1112) and merging into `main`.
- Repeating the alignment if `main` moves during review; the guide already
  requires that before the final merge.

Conflict resolution, the planner's internal structure and how tests are
rewritten are left to the implementing agent.
