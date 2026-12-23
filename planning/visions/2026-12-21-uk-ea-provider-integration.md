# uk_ea provider integration

Make the 11 agreed Environment Agency Hydrology API products available through
RivRetrieve's public retrieval API. `rr.find(provider="uk_ea", ...)` already
works offline, but `rr.fetch` refuses the provider because it is registered as
catalogue-only. After this Effort, users can fetch published flow, river level
and water temperature readings, inspect their series, and read EA's quality
fields as source annotations, without touching provider internals.

Verified implementation of this vision completes
[Effort #596](https://github.com/RivRetrieve/RivRetrieve/issues/596); publishing
the vision alone does not. The port belongs to
[#346](https://github.com/RivRetrieve/RivRetrieve/issues/346), with shared UK
context on [#582](https://github.com/RivRetrieve/RivRetrieve/issues/582). The
decisions below were confirmed in a `grill-me` discussion of #596 on
21 December 2026.

Follow [Step 5 of the provider-port guide](../../docs/maintenance/provider-ports.md#5-provider-integration),
the [testing guide](../../docs/maintenance/testing.md) and the
[evidence guide](../../docs/maintenance/evidence.md).

## Starting point

On `port/uk-ea` at `49c28c31`, `src/rivretrieve/_internal/providers/uk_ea/`
holds tested acquisition code that nothing registers:

- `config.py`: `config()` and `window_declarations()`;
- `fetch.py`: `UkEaRequestPlanner`;
- `parse.py`: `parse`;
- `declaration.py`: still `CatalogueOnly()`.

The [Step 4 handoff](https://github.com/RivRetrieve/RivRetrieve/issues/596#issuecomment-7889652798)
describes the acquisition contract. The
[retrieval vision](2026-12-20-uk-ea-retrieval-behavior.md) and the continuing
private record `research/uk-ea-source-access.md` in
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
hold its reasoning and evidence.

The handoff asked whether the public selection path always supplies the
catalogue measure identity (`uk_ea/measures`) that the planner requires. A probe
on 21 December 2026 indicates that it does. It registered the stages in a
throwaway copy and ran `rr.fetch` against a synthetic source. Selections by
station, physical filter, series ID, `pick` and bundle all reached the planner
with their identity, as did cache reuse and refresh. The catalogue has exactly
one measure for each of its 12,502 station-products. The probe was not a
repository test, so the tests below must establish this.

## Settled decisions

- **Registration.** Replace `CatalogueOnly()` with `LiveStages`, loaded lazily,
  using the existing pieces above. No credentials.
  `uk_nrfa/declaration.py` is the closest example.
- **Request interval.** Keep the 1-second minimum interval in the
  `uk_ea.hydrology` policy. EA publishes no numeric rate. The interval runs from
  request start to request start, so it adds nothing when a request takes longer
  than a second. In five spaced requests on 21 December 2026, measure checks took
  0.5 to 1.0 s, ten years of daily flow 2.3 s, and a year of 15-minute flow about
  4.1 s. The policy note calls the value a baseline "until the provider
  integration sets the retrieval policy"; reword it to describe a settled
  conservative choice.
- **One request in flight.** Keep this as an operating recommendation that a
  caller can override through `RequestPolicy`, not a hard publisher
  restriction. EA asks users to "ideally limit to one request in flight".
- **Source rules from Steps 1 to 4 are unchanged.** In particular: no batch API,
  no retention rule, no catalogue-wide availability check, no quality ranking or
  filtering, no relabelled timestamps, no derived products and no stitching with
  `uk_nrfa`. The questions drafted for EA stay unsent.

## Branches and order

Work on `port/uk-ea` and target it with every pull request for this Effort.

- **Do not merge `main` into `port/uk-ea` during this Effort.** `main` has moved
  its providers to the v4 station-metadata format under
  [#1423](https://github.com/RivRetrieve/RivRetrieve/issues/1423), while
  `uk_ea` still uses the earlier one.
  [#1432](https://github.com/RivRetrieve/RivRetrieve/issues/1432) owns aligning
  `uk_ea` with it, including the extra station fields and multi-valued `label`
  and `riverName`. Leave station metadata and the packaged catalogue as they are.
- **Do not merge the port into `main`.** That waits for Thiago's explicit
  approval in [#598](https://github.com/RivRetrieve/RivRetrieve/issues/598).
- **Agreed order:** this Effort, then the `uk_ea` part of #1432, then
  verification ([#588](https://github.com/RivRetrieve/RivRetrieve/issues/588)),
  user documentation ([#585](https://github.com/RivRetrieve/RivRetrieve/issues/585))
  and final review (#598). Full verification then covers the version that ships.

This assumes #1432 changes station metadata and the catalogue, not retrieval. If
it does affect retrieval, the relevant tests from this Effort need rerunning.

## Observable completion

`rr.find`, `rr.fetch` and `rr.series` work for all 11 products through normal
library use. Focused tests through the public API show that:

- identities, timestamps, values, units and `uk_ea.readings` annotations survive
  the complete engine path;
- the ways of selecting series above all reach the source with the right
  measure, and a product EA does not publish, such as daily mean level, is
  refused before any request;
- a `Missing` reading (null value), an empty window, an unknown measure
  (`no_match`) and a failed request stay distinct in the result;
- when one product fails, the others at that station still return, and the
  failure keeps its identity and reason;
- a response that reaches its row limit is split without losing or repeating
  readings, and one that cannot be split is reported as incomplete;
- cache reuse and refresh return the same observations and annotations as a
  direct fetch.

`tests/test_uk_nrfa_public.py` shows a suitable shape for these tests.
Reuse the planner-level coverage in `tests/test_uk_ea_retrieval.py` rather than
repeating every case.

Also required:

- **Genuine evidence:** retained EA responses replay through the public path
  under the private archive's reviewed process. The collection
  `uk_ea-retrieval-2026-12-20-v1` already backs
  `tests/test_uk_ea_retrieval_evidence.py`. The engine pads each public request
  by 2 days on either side, so choose public windows whose padded requests match
  a retained response. The long 15-minute flow, November 2026 daily flow and
  empty temperature captures should allow this. Do not change `fetch_padding` to
  fit the evidence. Captures that are too short to request publicly, and the
  unknown measure, which is not in the catalogue, stay covered by the existing
  planner-level replay, with synthetic inputs for the public tests of those
  cases. This Effort does not require a new capture. Evidence that this replay
  needs but cannot obtain is a blocker, not a pass.
- **Checks:** `uv run pytest --logic-only`, formatting, lint, type checks and
  the applicable controlled verification pass against reviewed revisions. Here
  that means the `uk_ea` catalogue, series, retrieval and new public tests.
  Archive `main` dropped the earlier station-metadata review file in `00de190`,
  which tests for other providers on this branch still read. If a wider run is
  needed, use an archive revision that has both that file and the `uk_ea`
  evidence, such as its parent `2e758e8`. Do not merge `main` to work around
  this.
- **Accurate public text:** update whatever registration makes false, such as
  the "catalogue only" notice in `docs/providers/uk_ea.md`, the README provider
  table and count, the coverage map's provider list, the generated reference
  tables, and tests that assert `CatalogueOnly`. The service policy's
  `operations` should also name the measure lookup. The full provider
  page stays in #585.
- **Records:** a Step 5 section and updated handoff table in the private
  research record; the `uk_ea` line on the
  [ports tracker (#870)](https://github.com/RivRetrieve/RivRetrieve/issues/870),
  changing only that line; and a safe closing summary on #596 with a handoff to
  #588 and #585.

The CAMELS-GB comparison and completed-port verification stay in #588.

Module layout, test design and exact wording are left to the implementer. If a
required behaviour cannot be met with the shared engine, raise a dedicated
shared-engine issue instead of hiding a rule in provider code. Return to the
maintainer if evidence would narrow the scope or reopen a settled decision.
