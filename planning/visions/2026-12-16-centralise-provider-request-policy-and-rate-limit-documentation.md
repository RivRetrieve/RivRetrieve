# Vision: Centralise Provider Request-Policy and Rate-Limit Documentation

Associated issue: [RivRetrieve/RivRetrieve#1280](https://github.com/RivRetrieve/RivRetrieve/issues/1280) (follow-up split out from `#698` after `#1113` delivered shared `PublisherServicePolicy` declarations, `RequestPolicy` / `ServicePolicyOverride` / `AccountQuotaAllowance`, and offline inspection via `rr.policy(...)`). Implementing this vision completes `#1280`.

## Outcome

Create one authoritative, drift-checked home for RivRetrieve's request-policy mechanics, operating defaults, and cross-provider service policies, optimised for efficient agent parsing without sacrificing human readability, and make all 29 provider pages under `docs/providers/` concise, consistent, and free of hardcoded RivRetrieve pacing numbers.

Today, request-policy documentation is fragmented and prone to drift:

- `docs/usage.md#request-policies-and-rate-limits` (~65 lines inside a 635-line guide) and `docs/reference.md` document the shared policy API, while no generated cross-provider policy table exists.
- Newer and earlier provider pages (`ar_ina`, `at_ehyd`, `be_wal`, `bg_nimh`, `co_ideam`, `de_pegelonline`, `ie_opw`, `it_arpae`, `nl_rws`, and `batch_size=50` in `usgs_nwis`) hardcode RivRetrieve's operating defaults inline in prose (some already drifted, such as `at_ehyd` and `co_ideam` stating 1 req/s while declaring `0.5 s` / `0.1 s`), and `ch_foen` duplicates generic `rivretrieve.quota` wait-logging mechanics from `usage.md`.
- Earlier provider pages (`au_bom`, `lt_lhmt`, `pe_senamhi`, `no_nve`) describe rate limits ad hoc without linking to `rr.policy(...)` or the shared policy guide.
- Most earlier provider pages do not link to request-policy documentation at all.

## Scope Boundaries

**In scope:**

- New dedicated user guide `docs/request-policies.md` (indexed in `mkdocs.yml`, `docs/README.md`, and the `## Documentation` list of `README.md` with an absolute `https://rivretrieve.github.io/...` link matching `Station metadata`).
- Updates to `docs/usage.md`, `docs/reference.md`, and (if wording mentions generated tables) `docs/development-conventions.md`.
- Updates to all 29 provider pages in `docs/providers/*.md`.
- Extension of `scripts/generate_reference.py` to generate and `--check` the cross-provider service-policy table in `docs/request-policies.md`.
- Updates to `docs/maintenance/provider-ports.md` (Section 7, user documentation) so future provider ports follow the new convention.
- Updates to `tests/test_documentation.py` (and `tests/test_reference_contracts.py` if needed) to verify links, syntax, zero table drift, and provider-page policy-row conformance.

**Out of scope:**

- Any changes to runtime library behavior, transport policy enforcement, `rr.policy(...)` output, or provider `PublisherServicePolicy` declarations in `src/`.
- Changes to packaged catalogues, fixtures, or verification evidence.
- Rewriting unrelated sections of `docs/providers/*.md`, `docs/usage.md`, or `docs/reference.md`.

## Settled Decisions & Constraints

### 1. Dedicated, agent-optimised central guide (`docs/request-policies.md`)

- **Placement optimised for agents and humans:** Place the authoritative request-policy guide on its own focused page, `docs/request-policies.md` (parallel to `docs/station-metadata.md`), listed in `docs/README.md` and `mkdocs.yml`. An agent following a link from a provider page can read one compact, self-contained file rather than pulling in 635 lines of `docs/usage.md` or 554 lines of `mkdocstrings` directives plus 23 KB of `docs/_generated/reference-tables.md`.
- **Inline marker-bounded generated table:** Render the cross-provider service-policy table **directly inline** inside `docs/request-policies.md` between explicit markers (for example `<!-- service-policies:start -->` and `<!-- service-policies:end -->`, mirroring `<!-- fields-by-provider:start -->` in `docs/station-metadata.md`) rather than behind a `--8<--` snippet include. This gives agents reading the raw Markdown file and humans reading on GitHub or MkDocs both the guide prose and the complete service-policy table in one read, with zero indirection.
- **Guide contents:** `docs/request-policies.md` owns:
  - The three policy layers and precedence rules (established publisher restrictions and correctness bounds, RivRetrieve operating recommendations, caller preferences and `AccountQuotaAllowance`, plus environment defaults `RIVRETRIEVE_MAX_QUOTA_WAIT` and `RIVRETRIEVE_MAX_IN_FLIGHT`).
  - Shared transport defaults that are identical across all 34 built-in services (`timeout_seconds=60`, `max_attempts=3`, `backoff_seconds=(1.0, 2.0)`, `max_retry_delay_seconds=60`, `max_pending_results=8`, `max_quota_wait=None`), stated once in prose rather than repeated in every table row, plus a brief note on bulk-download streaming defaults (`stream_read_timeout_seconds`, `stream_chunk_bytes`) and header-guided rate-limit feedback (`rate_limit_feedback`, currently declared by `usgs_nwis.waterdata`).
  - Offline inspection examples with `rr.policy(...)` (including `EffectivePolicy.to_polars()` and `auth_tier`).
  - Process-local coordination scope, quota pause waiting (`max_quota_wait`), `rivretrieve.quota` `WARNING` logging for pauses of 5 seconds or longer, `KeyboardInterrupt` interruptibility, `QUOTA_WAIT_EXCEEDED`, `QUOTA_EXHAUSTED`, and `PolicyViolationError`.
  - The generated cross-provider service-policy table covering every declared service across all 29 built-in providers.
- **Existing page integration:**
  - Keep `docs/usage.md#request-policies-and-rate-limits` as a short practical summary (preserving the `#request-policies-and-rate-limits` anchor so existing internal and external links stay valid) that links to `docs/request-policies.md`.
  - Add a brief cross-link from `### policy` in `docs/reference.md` to `docs/request-policies.md`, matching how `### metadata` links to `docs/station-metadata.md`.

### 2. Automated generation and drift checking (`scripts/generate_reference.py`)

- Extend `scripts/generate_reference.py` as the single offline composition root (`uv run python scripts/generate_reference.py` to regenerate, `--check` to verify) so it manages both `docs/_generated/reference-tables.md` and the marked service-policy table in `docs/request-policies.md`.
- Keep generation strictly offline: read from `load_manifest(BUILTIN_PROVIDER_IDS)` and `PublisherServicePolicy` / policy resolution without calling `providers()` (which reads `.env`) or touching the network.
- Because `docs/hooks.py` runs `scripts/generate_reference.py --check` in `on_pre_build`, strict MkDocs builds (including `tests/test_reference_contracts.py`) will automatically fail if any provider's `service_policies` drift from `docs/request-policies.md`. `tests/test_documentation.py` checks generated outputs directly (monkeypatching `hooks.subprocess.run` in its hook tests) and must be explicitly extended to check `docs/request-policies.md` as well.
- Guard the prose-collapsed uniform transport defaults against silent future drift: `scripts/generate_reference.py --check` (or `tests/test_documentation.py`) must verify that the defaults collapsed into prose (`timeout_seconds`, `max_attempts`, `backoff_seconds`, `max_retry_delay_seconds`, `max_pending_results`, `max_quota_wait_seconds`) still match across all built-in services, or render any future exceptions automatically.
- The generated table must faithfully represent all declared services across all built-in providers (currently 34 services, 35 service-tier rows because `usgs_nwis.waterdata` declares both `anonymous` and `keyed` recommendations/quotas):
  - Include provider link (`[`<id>`](providers/<id>.md)`), service ID, auth tier, operations (so bulk/catalogue-only services such as `ca_eccc.msc_geomet` are unambiguous), minimum interval, concurrency (`max_in_flight`), batch/page/window limits, and declared quotas.
  - Explicitly distinguish **established publisher restrictions / correctness bounds** from **RivRetrieve operating recommendations** so readers can tell which limits are enforced upstream vs. RivRetrieve's polite defaults.
  - Surface declared `PublisherServicePolicy.*_restriction` / `PolicySetting.publisher_bound` caps even when the resolved effective value is `None` or a tighter operating recommendation. Specifically, `ch_foen.bafu_graphql` (`page_size` bound `10000`, effective `None`), `ee_est.keskkonnaandmed` (`page_size` bound `20000`, effective `None`), and `fr_hubeau.api` (`page_size` bound `20000`, recommended `2500`) must not have their hard publisher bounds silently dropped by inspecting only `effective.<field>` and `setting.basis`.

### 3. Uniform per-provider pages (`docs/providers/*.md`)

- **Top summary-table row on all 29 pages:** Add a `Request policy` row to the opening key-value summary table on every `docs/providers/*.md` page, directly mirroring the existing `Station metadata` row (`... See [Fields by provider](../station-metadata.md#fields-by-provider)`).
  - State the one-line source fact (for example, `No published numeric rate limit` or the published quota/tier/limit), the offline inspection call `rr.policy("<provider>")`, and a link to `../request-policies.md` (or its cross-provider table anchor).
- **Remove hardcoded RivRetrieve defaults and duplicated mechanics prose:**
  - Remove RivRetrieve operating-recommendation numbers (`0.25 s`, `1.0 s`, `max_in_flight=2`, "at most one/two requests per second", `batch_size=50` default, etc.) and generic override/logging boilerplate from provider page prose (`ar_ina`, `at_ehyd`, `be_wal`, `bg_nimh`, `ch_foen`, `co_ideam`, `de_pegelonline`, `ie_opw`, `it_arpae`, `nl_rws`, `usgs_nwis`, and any other occurrences found during full-page audit).
- **Preserve genuine source-published constraints in body prose:**
  - Keep concise provider-specific body prose where a provider page explains genuine publisher-stated rate limits, auth tiers, response/window caps, or access/courtesy conditions, and link to `../request-policies.md` and `rr.policy("<provider>")` rather than re-explaining RivRetrieve's shared policy machinery. Examples already present in provider prose on `main`:
    - Published quotas / rate limits: `ch_foen` (500 requests / rolling 5 min per IP, HTTP 403, process-local IP caveat), `lt_lhmt` (180/min and 20,000/day per IP), `pe_senamhi` (at most 1 req/s, no concurrent requests, datacenter IP timeouts), `usgs_nwis` (anonymous vs. keyed `USGS_API_KEY` 1,000/hour account allowance, `page_size=50000`, and `AccountQuotaAllowance`).
    - Unpublished limits or non-numeric service terms/caps: `no_nve` (unpublished per-key and response limits), `at_ehyd` (own-use / no-paid-resale terms), `be_wal` (SPW Art. 5 against server overloading), `ie_opw` (automated-access email notice to `waterlevel@opw.ie`), `ee_est` (20,000-row `f_hydroseire` response cap).
  - For declared publisher restrictions or correctness bounds that are not currently discussed in provider body prose (`br_ana` 366-day window, `fi_syke` 500-row OData page, `fr_hubeau` 20,000-row pagination cap, `ch_foen` 10,000-row cap), surfacing them via the `Request policy` summary row and the generated cross-provider table is sufficient; do not invent redundant new body sections.
  - Do not add boilerplate `## Request policy` or `## Rate limits` H2 sections to the ~20 providers that have no published numeric limits or special access constraints.

### 4. Maintainer guidance, tests, and documentation style

- Update `docs/maintenance/provider-ports.md` (Section 7, "User documentation") to document the required `Request policy` summary-table row and state that provider pages must link to `../request-policies.md` and `rr.policy("<provider>")` instead of repeating RivRetrieve's operating defaults in prose.
- Extend `tests/test_documentation.py` to:
  - Include `docs/request-policies.md` in `PAGES` for local link, anchor, and Python syntax checks (and verify `rr.policy(...)` example output if practical offline, similar to `test_station_metadata_examples_match_documented_output`).
  - Verify the generated service-policy table in `docs/request-policies.md` matches `scripts/generate_reference.py` (no drift).
  - Verify every `docs/providers/*.md` page contains the `Request policy` summary row linking to `../request-policies.md` and referencing `rr.policy("<provider>")`.
- Follow `docs/AGENTS.md` across all edited and newly written prose: plain, concrete language for hydrology readers with basic Python knowledge, no em dashes, no rhetorical contrastive negation (`not merely X, but Y`), and verified output in Python code examples.

## Verified Repository Facts (`main` at `426ffb64`)

- **Built-in providers and services:** 29 built-in providers in `BUILTIN_PROVIDER_IDS`, matching the 29 files in `docs/providers/*.md` 1-to-1; 34 `PublisherServicePolicy` declarations in total, yielding 35 service-tier rows (`usgs_nwis.waterdata` is the only service with both `anonymous_recommendations` and keyed `recommendations`).
- **Transport defaults:** Across all 34 services, `timeout_seconds=60.0`, `max_attempts=3`, `backoff_seconds=(1.0, 2.0)`, `max_retry_delay_seconds=60.0`, `max_pending_results=8`, and `max_quota_wait_seconds=None` are uniform. Streaming bulk defaults vary: `stream_read_timeout_seconds=120.0` on bulk-download services (`ca_eccc.hydat`, `cl_dga.mop_bulk`, `pl_imgw.danepubliczne`) vs. `60.0` elsewhere, and `stream_chunk_bytes=262144` on `ca_eccc.hydat` and `cl_dga.mop_bulk` vs. `65536` elsewhere. `usgs_nwis.waterdata` uniquely declares `rate_limit_feedback`.
- **Provider summary tables:** All 29 `docs/providers/*.md` files begin with a two-column Markdown summary table that already includes a `Station metadata` row pointing to `../station-metadata.md#fields-by-provider`.
- **Existing doc checks:**
  - `docs/hooks.py` runs `scripts/generate_reference.py --check` in `on_pre_build`.
  - `tests/test_documentation.py` checks local links, heading anchors, Python block syntax, and `docs/_generated/reference-tables.md` currency.
  - `tests/test_reference_contracts.py` executes a strict MkDocs build (`mkdocs.commands.build.build` with `strict=True`) using synthetic map/explorer assets, validating nav, hooks, and strict links offline during `uv run pytest --logic-only`.

## Left Open to Implementation

- Exact column layout, labels, and basis markers inside the generated service-policy table (so it stays scannable in both raw Markdown and MkDocs HTML while clearly distinguishing hard restrictions / correctness bounds from operating recommendations).
- Exact heading and anchor name for the cross-provider table inside `docs/request-policies.md` (for example `## Policies by provider` / `#policies-by-provider`) and whether provider summary rows link to `../request-policies.md` or directly to that anchor.
- Exact wording of each provider's `Request policy` summary row and trimmed source-constraint prose, following `docs/AGENTS.md`.
- Whether `docs/request-policies.md` also includes a runnable offline example test in `tests/test_documentation.py`.

## Externally Observable Evidence of Success

- `docs/request-policies.md` exists, is listed in `mkdocs.yml`, `docs/README.md`, and `README.md`, explains the full request-policy model and shared defaults, and embeds the generated service-policy table inline between markers with one row per built-in service and auth tier (currently 35 rows across 34 services).
- `docs/usage.md#request-policies-and-rate-limits` remains valid as a concise summary linking to `docs/request-policies.md`, and `docs/reference.md#policy` cross-links to `docs/request-policies.md`.
- Every `docs/providers/*.md` page (all 29) has a `Request policy` row in its top summary table referencing `rr.policy("<provider>")` and linking to `../request-policies.md`, with no hardcoded RivRetrieve pacing defaults or duplicated generic quota-wait mechanics left in provider prose, while preserving real publisher-stated limits and terms.
- `docs/maintenance/provider-ports.md` documents this convention for future provider ports.
- `uv run python scripts/generate_reference.py --check` exits 0 and detects drift in both `docs/_generated/reference-tables.md` and `docs/request-policies.md`.
- `uv run pytest --logic-only` (including `tests/test_documentation.py` and the strict MkDocs build in `tests/test_reference_contracts.py`), `uv run ruff check`, and `uv run ruff format --check` all pass cleanly.
