# Vision: Netherlands (`nl_rws`) engine sync and Step 8 review fixes

- **Issue:** [#1055](https://github.com/RivRetrieve/RivRetrieve/issues/1055) (Step 8 final review)
- **Coordination:** [#355](https://github.com/RivRetrieve/RivRetrieve/issues/355), tracker [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
- **Target branch:** `port/nl-rws`. All work lands there; the final pull request then merges `port/nl-rws` into `main`.
- **Owner and Step 8 reviewer:** Nicolas Lazaro (@CooperBigFoot). Thiago handed full responsibility for the Netherlands port to him. He approves the port for `main` on the condition that the outcomes below are delivered and verified.
- **Completes #1055:** yes, once `port/nl-rws` with these changes has merged into `main` and the Netherlands entry in #870 is ticked with the merged pull request.

## Why this work exists

Steps 1–7 (#1048–#1054) are closed. At `db9a8973` the port passes its own checks: 122 `nl_rws` and frequency tests pass, and so did the live review notebook. It still cannot merge, for two reasons.

1. **The branch is built for an engine that `main` has replaced.** `port/nl-rws` forked from `main` at `ef8dc601` (26 Nov). `main` (`d3e92818` when this vision was written) is now 97 commits ahead. Those commits include:
   - shared publisher request policy and the migration of every built-in provider to it (#1128, #1130, #1133);
   - columnar v3 catalogues with lazy provider declarations (#1134, #1141, #1146);
   - the v3 documentation overhaul (#1137, #1145);
   - several new ports (uk_nrfa, ie_opw, be_wal, si_arso, ee_est).

   On current `main`, the `nl_rws` declaration as written would make the built-in provider manifest refuse to load, breaking every provider, and its v2 catalogue would be rejected.
2. **The Step 8 review found defects** in failure handling, missing-value handling, catalogue provenance and user documentation. The owner decided that all of them block the merge and are fixed in this vision.

The outcome is a Netherlands provider that runs on the current core engine, keeps RivRetrieve's promise that a failed request, an absent row and a null value stay distinct, and documents its datums and missing values accurately.

## Outcome 1: run on the current core engine

### Sync with `main`

Bring `port/nl-rws` up to date with the current `origin/main`. Earlier ports synced by merging `main` into the port branch (be_wal `3c3d57ae`, ie_opw). A trial merge at `db9a8973` gave textual conflicts only in:

- `README.md`;
- `docs/assets/coverage-map.png`;
- `tests/test_catalogue_descriptor.py`, `tests/test_catalogue_evidence.py`, `tests/test_catalogue_origin_certification.py`, `tests/test_discovery.py` and `tests/test_frequency.py`.

When resolving them, combine `nl_rws` with the providers added on `main`; do not drop either side.

Provider and country counts must match `main` *at the time of the sync*. Other ports may merge first; Germany is open in #1154. Known places that hard-code counts:

- `tests/test_frequency.py`;
- `tests/test_provider_service_policies.py`;
- `tests/test_catalogue_lazy_pushdown.py`, including the `test_all_<n>_packaged_catalogues_v3_and_terms_parity` name and its directory count;
- the provider and country sentence in `README.md`, checked by `tests/test_coverage_map.py::test_catalogue_counts_match_readme_and_observation_capabilities` through `docs/scripts/coverage_map.py` (`PROVIDER_COUNTRY`, where NLD moves out of `PLANNED_COUNTRY`);
- the prose counts in `docs/catalogue-provenance.md`.

After the merge, regenerate `docs/_generated/reference-tables.md` and `docs/assets/coverage-map.png`.

### Provider declaration

Follow the contract in `docs/maintenance/provider-ports.md` (Step 5) on `main`. Use `ie_opw/declaration.py` and `uk_nrfa/declaration.py` as examples.

- **Lazy stages.** Load stages lazily through `LiveStages(stages_loader=...)`. `declaration.py` must not eagerly import `config`, `fetch` or `parse`. The stages object must not have a `fetch` attribute, which `main` rejects as legacy. It provides `observation_source`, `config`, `window_declarations`, `request_planner` (`NlRwsRequestPlanner`), `parse` and `parse_group`. `tests/test_catalogue_lazy_pushdown.py` checks that importing `rivretrieve`, `rr.providers()` and `rr.policy()` load no provider stage modules.
- **Service policy.** Declare one `PublisherServicePolicy` for the DDAPI 2.0 host `https://ddapi20-waterwebservices.rijkswaterstaat.nl`. Rijkswaterstaat publishes no numeric rate limit, and the Step 4 vision settled on the shared conservative pacing (at least 1 s between requests). So:
  - recommend `minimum_interval_seconds=1.0` and `max_in_flight=1`, with a reason and a note saying no numeric limit is published;
  - do not set a `request_window_days` that conflicts with the existing 90-day `NVT` and 3,650-day `GEM24H` request spans.

  Whether the planner names the policy's `service_id` explicitly is the implementer's choice; most migrated providers do.
- **Tests.** Update the tests that import `_Stages` directly (`tests/test_nl_rws_retrieval.py`). The generic policy-registration test covers `nl_rws` through `BUILTIN_PROVIDER_IDS` once the count is updated. A dedicated policy test, like the one for ie_opw in `tests/test_provider_service_policies.py`, is optional.

The module-level `fetch()` helper in `nl_rws/fetch.py` may stay as a helper, as in `ie_opw`.

### Rebuild the packaged catalogue as v3

The packaged catalogue at `nl_rws/catalogue/` is format version 2:

- it ships `source_series.json`;
- it has no `physical_facts.parquet` or `source_series.parquet`;
- its provenance pins RivRetrieve build revision `05fc3c93…`, which is no longer in the repository's history.

Rebuild the catalogue with `nl_rws/generate_catalogue.py` from the inputs retained in the private [verification-evidence](https://github.com/RivRetrieve/verification-evidence) archive. The `nl_rws` build inputs and collection `nl_rws-verification-2026-11-27-v1` are recorded in the current `provenance.json`. The rebuild runs offline and needs no live Rijkswaterstaat calls.

Follow the ie_opw (`a715a34e`) and be_wal (`23c4dfa6`) precedent:

- run a genuine rebuild;
- pin build revisions that are reachable on the branch;
- record new build inputs in the archive where its process requires it.

The generator code itself appears compatible: `build_catalogue_metadata` on `main` emits the v3 files. Its provenance handling still needs the fix below.

The rebuilt station list must keep the same content unless a difference is explained:

- 1,706 stations in `EPSG:4258`;
- 10 products;
- the same available and unknown station-product claims;
- licence and attribution matching the verified catalogue terms.

`tests/test_catalogue_origin_certification.py` on `main` rebuilds committed artifacts from retained evidence and requires byte equality for the catalogue tables, so it must pass against genuine inputs. Do not weaken it, and do not substitute derived data.

### Catalogue provenance must reflect what was checked

`generate_catalogue.py` (around lines 413–454 at `db9a8973`) can write provenance it never verified:

- With no input receipt, it falls back to hardcoded native revisions and hashes.
- It writes hardcoded sha256 values for `01b_catalogus_extended.json` and for the terms receipt (`acquisition-receipts.json`, around line 462), without hashing the bytes.
- It falls back to a fixed `retrieved_at`, and reuses the native table's `retrieved_at` for the other recordings (around lines 452 and 460) instead of each file's own recorded time.

Recorded hashes, sizes and retrieval times must come from the actual inputs and receipts. If a required receipt is missing or does not match, the build fails instead of filling in values. `dk_vanda`'s reader is the in-repository precedent.

## Outcome 2: keep failures, absence and missing values distinct

RivRetrieve promises that a failed request, a successful answer with no data, and a published row without a value mean different things (`docs/usage.md`, `docs/architecture.md`). Supported source failures are kept as outcomes at the series isolation boundary, so independent series still return. Only internal contract violations raise.

Isolate each failure as narrowly as the available identity allows, so that healthy sibling series still return. For example, a failure in `other:F230` at Lobith must not discard `other:F216`.

1. **A failed request must fail every series it covers.** `_failure_series` in `nl_rws/fetch.py` (around lines 104–122) attributes a failure to the *first* known series matching the station and product, ignoring the requested scope. At Lobith, discharge is published under two measurement methods (`other:F216` and `other:F230`). If their request fails, only one is marked failed, and the other looks like a successful empty series. When no series is known, the code invents a series identity (`nl_rws_failed_series…`) that the source never published.

   Follow the shared default (`_failure_targets_for_consumers` in `request_planning.py` on `main`): target every known series matching the need's scope, otherwise a `SourceRequestTarget`. Using the shared default directly, instead of a provider override, is acceptable.
2. **A server error must not look like "no data".** `parse.py` (around lines 62–64) treats a response without `WaarnemingenLijst` as an empty answer, which then becomes a complete, cache-reusable "no match". It never reads the response's `Succesvol` flag.
   - A response that reports failure (`Succesvol` not true), or a non-empty body without the observation list, must become a failed outcome.
   - Genuine empty answers stay "no match": HTTP 204 for a window with no data, and a successful response with an empty `WaarnemingenLijst: []`.
   - Before settling the exact rule, check the retained HTTP 200 captures for successful responses that legitimately lack the list.
   - We do not know whether DDAPI 2.0 ever sends a 200 error; the fix is a guard, and its test may use a synthetic response.
3. **One malformed series must not abort the whole fetch.** `series.py` (around lines 355–359) raises `FatalContractError` when an admitted response series lacks `WaardeBepalingsMethode.Code`. A source defect at one station then aborts a multi-station `rr.fetch`. It must instead become an isolated source failure.

   Without the code, the entry has no series identity, because `series_id` includes the method. So:
   - the unidentifiable entry yields a failed outcome for that station and product, with no series id and a reason naming the missing code;
   - valid sibling series in the same response still return.

   This supersedes the Step 3 vision's "fail loudly" wording for this case.
4. **Guard against two values at one time in one series.** `parse.py` groups response entries into series by measurement method only. It ignores sampling height (`Bemonsteringshoogte`), reference plane (`Referentievlak`, whose catalogue values include `WATSGL` and `BODM`) and commissioning agency. Entries with the same method that are split across these secondary fields are merged into one series on purpose (`parse.py` around lines 124–126). It is unknown whether any station publishes, say, two temperature depths under one method. If one does, two different values would end up at the same timestamp in one series.

   Add a guard:
   - **Conflicting values fail the series.** If one series has rows at the same timestamp with different values or annotations, that series alone becomes a failed outcome, with a reason naming the conflict. Sibling series still return.
   - **Exact duplicates are not a conflict.** Rows identical in time, value and annotation may be kept as one row.
   - **Check against retained evidence.** Run the guard against the retained responses, including Lobith, so that no series that works today fails. Record what the evidence shows about parallel depths.

   Changing series identity to include these fields is **not** part of this vision.

### Missing values: only the numeric sentinel blanks a value

Rijkswaterstaat marks missing readings in two ways:

- the value is a numeric sentinel (`9.99999e+37`, or `.999999E+38` in alphanumeric fields);
- the quality code `Kwaliteitswaardecode` is `"99"` (Aquo: *Hiaatwaarde*, gap).

Today `series.py` (around lines 259–265) nulls the value when **either** marker is present. In the retained Lobith evidence the two always coincide (211,262 rows).

**Decision:** only the sentinel turns a value into null. A row with code `"99"` and a real numeric value keeps that value, and its `nl_rws.observation` annotation still shows `"99"`, so users can apply the agency's judgement themselves. RivRetrieve shows source quality flags but does not act on them. In both cases the row and its annotation are preserved.

The existing sentinel detection stays as it is (`series.py` around lines 263–272):

- numeric values at or above the `1e37` threshold, and non-finite or non-numeric values;
- the alphanumeric `.999999E+38` form.

Only the rule that nulls a value because of the quality code alone is removed. This supersedes the part of the Step 3 vision (§4) that classifies any code-`"99"` row as a published null. Existing expectations change accordingly; for example, `tests/test_nl_rws_series.py` around line 190 expects `(12.3, "12.3", "99")` to be missing.

A missing `Waarde_Numeriek` also produces a null value. Document this.

Tests must show:

- a sentinel row gives null plus its annotation;
- a code-`"99"` row with a real value keeps the value;
- a normal row is unchanged.

## Outcome 3: accurate user documentation

Update `docs/providers/nl_rws.md` and the related code text. Keep the prose rules in `docs/AGENTS.md`.

- **Vertical datums.** The docs currently say stage referenced to `NAP`, `MSL` and `TAW` is relative to mean sea level. That is wrong: `TAW` (the Belgian *Tweede Algemene Waterpassing*) zero lies about 2.3 m below `NAP`, and `NAP` is not defined as mean sea level.
  - **Code: settled, keep it.** It records the named datum in `vertical_datum` and uses `vertical_reference="above_sea_level"` for `NAP`, `MSL` and `TAW`, like other national datums such as DVR90 in `dk_vanda`. `PLAATSLR` stays not established.
  - **Docs:** state that each series is relative to its named datum, and that datums must not be mixed without conversion.
  - **Evidence:** cite official definitions of the datums where they can be retained. Say clearly what remains unconfirmed; the research record still lists official datum definitions as an open unknown. Document unknowns rather than resolving them by assumption.
- **Missing values.** Describe the decision above: only the sentinel blanks a value, code `"99"` is shown as an annotation, and a missing `Waarde_Numeriek` becomes null.
- **Quality code descriptions.** The annotation descriptions and docs gloss `"25"` as "qualified" without a cited source, and the `reference_url`s point to portal home pages (`annotations.py` around lines 23–33). Either cite the Aquo domain table for these codes or drop meanings that cannot be sourced.
- **Excluded groupings.** The docs list only `GETETBRKD2` and `GETETM2`. The code excludes every non-empty `Groepering`, including others in the catalogue such as `EXTMWTHTE2`. Say so accurately.
- **Request pacing.** As other provider pages on `main` do (for example `be_wal.md` and `ie_opw.md`), state the operating recommendation and point to `rr.policy(...)`.
- **Caribbean and offshore stations.** The catalogue includes Bonaire and North Sea platform locations, reported by the source as `ETRS89` and packaged as `EPSG:4258`. Keep the source-reported CRS and add a short note.
- Re-check the Lobith example live after the changes, and update its date and output if they differ.

### Minor items, when cheap

- The recorded HTTP 400 test in `tests/test_nl_rws_recorded.py` checks only that the retained body is non-empty, then replays a synthetic response. Replay the retained body if practical.
- Evidence strings that describe Aquo definitions (for example `AQUO_GEM24H_EVIDENCE`) should cite the Aquo domain URL.

## Out of scope

- Changes to the porting guide (`docs/maintenance/provider-ports.md`). The owner is updating it separately.
- New products or groupings, such as hourly means (`GEMH`) or tidal extremes. Also any change to the admitted scope settled in Steps 1–4.
- Changing series identity beyond the duplicate guard above.
- Rewriting the earlier Step 1–7 visions.

## Evidence of success

- `port/nl-rws` contains current `origin/main`.
- On the merged result:
  - `uv run pytest --logic-only` passes in full;
  - `ruff format --check`, `ruff check` and `ty check src` pass;
  - `scripts/generate_reference.py --check` passes;
  - the coverage map is regenerated.
- The catalogue rebuild and certification tests pass against the genuine retained inputs. `verify.py --catalogue-inputs` is rerun where the archive process requires it. If mandatory private evidence is unavailable, report it as blocked; do not weaken a check.
- New focused tests show each fix in Outcome 2 failing before the change and passing after it.
- The user documentation matches the behavior, and the Lobith example was re-checked live.
- The final pull request from `port/nl-rws` to `main` passes required checks. After it merges, #870 is ticked with the merged pull request and #1055 is completed.

## Risks and open facts

- Whether DDAPI 2.0 ever returns HTTP 200 with `Succesvol: false`, and whether any station publishes parallel depths under one measurement method, is unknown. The fixes above are guards and do not depend on the answer.
- The rebuild depends on access to the private evidence archive. The owner has write access.
- If another port merges into `main` first, the sync must be repeated and the counts updated before the final merge.
