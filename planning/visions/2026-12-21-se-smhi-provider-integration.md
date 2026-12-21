# Sweden: SMHI Hydrological Observations (`se_smhi`) — provider integration

Promote Sweden's *Sveriges meteorologiska och hydrologiska institut* (`SMHI`)
Hydrological Observations Open Data REST API (`se_smhi`) from `CatalogueOnly()`
to lazy `LiveStages` on `port/se-smhi` under
[Effort #1488](https://github.com/RivRetrieve/RivRetrieve/issues/1488) and
[Program #359](https://github.com/RivRetrieve/RivRetrieve/issues/359) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)) so all four
in-scope river products and `se_smhi.quality` annotations work end-to-end
through RivRetrieve's public discovery, selection, policy, retrieval, caching,
and bundle APIs. Completing the integration, contract updates, public/recorded
tests, and controlled verification described here completes `#1488`; publishing
this vision alone does not.

Follow [Step 5 of the provider-port guide](../../docs/maintenance/provider-ports.md#5-provider-integration).
In `RivRetrieve/RivRetrieve`, target `port/se-smhi` as the base branch for all
PRs in Steps 1–7 (**never `main`**). Keep `#870` unchecked (`- [ ] 🚧`) until
Step 8 merges `port/se-smhi` into `main`.

## Established context

Build on the completed [Step 1 access record (#1484)](2026-12-21-se-smhi-source-scope-and-access.md),
[Step 2 Format v4 station catalogue (#1485)](2026-12-21-se-smhi-station-catalogue-and-metadata.md),
[Step 3 series identity and physical meaning (#1486)](2026-12-21-se-smhi-series-identity-and-physical-meaning.md),
and [Step 4 retrieval behavior (#1487)](2026-12-21-se-smhi-retrieval-behavior.md)
at `port/se-smhi` revision `82e1f42cea2b2e84349a1bbd0c694980a7f7436b` and
`RivRetrieve/verification-evidence` `main` revision `2463e53`.

The four in-scope river products are already built, tested at the driver layer,
and verified against retained SMHI captures (`maintenance/observations/se_smhi/retrieval`):

| `product_id` | Param | Quantity / Unit | Frequency | Time zone / Clipping axis | Rolling feeds |
|---|---|---|---|---|---|
| `discharge_daily` | `1` | `discharge` (`m³/s` → `m3/s`) | `P1D` | `+02:00` (`CALENDAR_DATE`) | `latest-day` |
| `discharge_15min` | `2` | `discharge` (`m³/s` → `m3/s`) | `PT15M` | `+00:00` (`SOURCE_TIMESTAMP`) | `latest-day`, `latest-hour` |
| `discharge_monthly` | `10` | `discharge` (`m³/s` → `m3/s`) | `P1M` | `unknown` (`CALENDAR_MONTH`) | archive only |
| `water_temperature` | `4` | `temperature` (`°C` → `degC`) | `P1D` | `+02:00` (`CALENDAR_DATE`) | archive only (1946–2003) |

All four products carry `statistic = source_silent`, `variant = None`,
`namespace = "se_smhi.hydroobs.v1"`, and observation-level quality codes
`G` / `Y` / `O` in `SE_SMHI_QUALITY_SCHEMA` (`se_smhi.quality`).

## Settled integration requirements

1. **Lazy `LiveStages` declaration (`src/rivretrieve/_internal/providers/se_smhi/declaration.py`):**
   - Replace `CatalogueOnly()` with `LiveStages(stages_loader=_load_stages)`
     while keeping `declaration.py` completely free of eager `config`, `fetch`,
     `parse`, or `series` imports so offline discovery (`rr.find`,
     `rr.metadata`, `rr.policy`) loads only catalogues and declarations.
   - `_load_stages()` returns a live-stages type with
     `observation_source = "live"`, `config = _config()`,
     `window_declarations = _window_declarations()`,
     `request_planner = SeSmhiRequestPlanner()`, and
     `parse = staticmethod(_parse)` (no `parse_group` is needed because every
     SMHI CSV URL serves a single `(parameter, station, period)`).
   - Keep `required_credentials = ()` (anonymous HTTPS `GET`).
2. **Service policy (`se_smhi.hydroobs`) and uniform transport defaults:**
   - Update `_HYDROOBS_POLICY` in `declaration.py` to:
     - `service_id="se_smhi.hydroobs"`
     - `host_origins=("https://opendata-download-hydroobs.smhi.se",)`
     - `operations=("observations", "catalogue_capture")`
     - `recommendations=OperatingRecommendation(minimum_interval_seconds=1.0, max_in_flight=1, reason=...)`
       (overridable RivRetrieve operating recommendation respecting SMHI's
       fair-use warning against unnecessary load / mass downloads and bounding
       peak memory on multi-decade ~59 MB `discharge_15min` CSVs; callers can
       override via `RequestPolicy`, `ServicePolicyOverride`, or
       `RIVRETRIEVE_MAX_IN_FLIGHT`).
     - Include clear `notes` explaining that SMHI publishes no numeric rate
       limit and callers can tune pacing.
   - **Keep uniform `timeout_seconds = 60.0`:** Do not set `timeout_seconds=120.0`
     on `_HYDROOBS_POLICY` (`scripts/generate_reference.py` enforces uniform
     `timeout_seconds == 60.0` across all built-in services, and SMHI's 59-year
     `2.09M`-row `p2/364` CSV transfers in `0.74 s` gzipped; callers can still
     raise `timeout_seconds` via `RequestPolicy`). Remove the three unused Step 4
     placeholder constants (`LIVE_MINIMUM_INTERVAL_SECONDS`, `LIVE_MAX_IN_FLIGHT`,
     `LIVE_TIMEOUT_SECONDS`) from `src/rivretrieve/_internal/providers/se_smhi/config.py`
     (and their test assertions in `tests/test_se_smhi_retrieval.py`) since
     `declaration.py` must not eagerly import `config.py`.
3. **Repository-wide `LiveStages` contracts & generated reference updates:**
   - **`docs/scripts/coverage_map.py`:** Add `"se_smhi": "SWE"` to
     `PROVIDER_COUNTRY` and remove `"SWE": "Sweden"` from `PLANNED_COUNTRY`
     (required by `tests/test_coverage_map.py` once `se_smhi` is no longer
     `CatalogueOnly`).
   - **`README.md`:** Update the headline provider/country counts
     (`thirty-one` → `thirty-two` providers, `twenty-eight` → `twenty-nine`
     countries), add the Sweden row
     (`| Sweden | Swedish Meteorological and Hydrological Institute (SMHI) | \`se_smhi\` | 878 | Open |`),
     and remove Sweden from the "Countries coming soon" list.
   - **Generated reference tables:** Run `scripts/generate_reference.py` to
     update `docs/_generated/reference-tables.md` (`se_smhi`: `catalogue-only`
     → `live`) and `docs/request-policies.md` (`se_smhi.hydroobs`:
     `observations`, `catalogue_capture`, `1 s`, `1`), and verify both
     `scripts/generate_reference.py --check` and
     `docs/scripts/metadata_fields.py --check` pass cleanly.
   - **Shared contract test registrations:**
     - Add `se_smhi`'s four `(ProviderId("se_smhi"), ProductId(...))` pairs to
       `tests/test_boundary_probe_harness.py`.
     - Add an overridable sequential policy test for `se_smhi.hydroobs` in
       `tests/test_provider_service_policies.py`.
4. **Public & recorded integration test suites:**
   Reuse the already-bound retained captures under
   `maintenance/observations/se_smhi/retrieval` (no new `RivRetrieve-evidence`
   captures or PR are required for Step 5):
   - **`tests/test_se_smhi_discovery.py`:** Offline public discovery & metadata
     coverage: `rr.providers()` (`access == "open"`, `credentials == []`),
     `rr.products("se_smhi")` (all 4 products), `rr.find` / `rr.pick` with
     physical predicates (confirming `quantity`, `frequency`, `time_zone`, and
     that `statistic="mean"` returns empty while omitting `statistic` matches
     `source_silent`), `rr.metadata` / `rr.metadata_fields` (878 stations,
     6 masked `(0, 0)` coordinates, 204 masked `catchmentSize <= 0`, verbatim
     extras), `rr.policy("se_smhi")` defaults and caller `RequestPolicy`
     overrides, and lazy `declaration.py` import isolation.
   - **`tests/test_se_smhi_public.py`:** Synthetic end-to-end `rr.fetch`
     tests across all four products: canonical units (`m3/s`, `degC`),
     `rr.series(result)`, `rr.annotations(result)` and
     `result.to_polars(annotations=...)` (`se_smhi.quality` `G`/`Y`/`O`),
     `to_bundle()` roundtrip, provenance (`Creative commons Erkännande 4.0 SE`),
     cache modes (`cache="reuse"`, `"refresh"`, `"bypass"`), `on_issue`,
     per-series failure isolation (`404`, `500`, malformed CSV), rolling `404`
     suppression with provenance URL retention, and multi-period deduplication
     with `corrected-archive > latest-day > latest-hour` precedence.
   - **`tests/test_se_smhi_recorded_public.py`:** Marked
     `@pytest.mark.recorded("maintenance/observations/se_smhi/retrieval")`,
     exercising public `rr.fetch` replay over retained SMHI captures (including
     `p1/2357`, `p2/2773`, `p2/364` 3-period replay + offline `cache="reuse"`,
     `p10/2357`, `p4/80057`, inactive rolling `404` `p1/10434` / `p2/8`,
     header-only `p2/90038`, and `UnknownStationError` on `rr.find` for
     `"99999999"`) plus `run_manifest_boundary_probes` across all four products.
     Pin the planner clock (`_now_fn`) to `2026-12-21` whenever replaying
     recent-window rolling captures so replay stays deterministic after
     `2026-12-24` (and query historical windows or pin `_now_fn` for
     `run_manifest_boundary_probes`).
   - **Cross-provider suites:**
     - Wire `se_smhi` (`p1/2357`, `quantity="discharge"`, `frequency="P1D"`,
       historical window `2024-01-01..2024-01-10` using
       `se-smhi-p1-s2357-ca-csv`) into
       `tests/test_public_representative_source_series.py`.
     - Wire `se_smhi` (`p1/2357` `se-smhi-p1-s2357-ca-csv` value-cell mutations
       across `BAD`, `boolean`, `null`, `zero`, `finite`) into
       `tests/test_live_numeric_values.py`.

## Explicit exclusions & deferred steps

- Do **not** make live network requests or add new private collections in
  `RivRetrieve/verification-evidence` during Step 5 (live-network verification,
  CAMELS-SE / external observational cross-check, and deep-history probes belong
  to [Step 6 (#1489)](https://github.com/RivRetrieve/RivRetrieve/issues/1489)).
- Do **not** rewrite the full user-facing guide `docs/providers/se_smhi.md` or
  regenerate `docs/assets/coverage-map.png` during Step 5 (both belong to
  [Step 7 (#1490)](https://github.com/RivRetrieve/RivRetrieve/issues/1490)).
- Do **not** merge into `main`, tick `#870`, or start Steps 6–8.

## Verification & acceptance criteria

1. `ruff check`, `ruff format --check`, and `ty check` pass across all modified
   and new `se_smhi` and shared test/doc files.
2. `docs/scripts/metadata_fields.py --check` and
   `scripts/generate_reference.py --check` pass.
3. Offline public tests pass (`pytest --logic-only`) across:
   - `tests/test_se_smhi_discovery.py`, `tests/test_se_smhi_public.py`,
     `tests/test_se_smhi_retrieval.py`, `tests/test_se_smhi_series.py`,
     `tests/test_se_smhi_catalogue.py`
   - `tests/test_provider_architecture_contracts.py`,
     `tests/test_provider_service_policies.py`, `tests/test_coverage_map.py`,
     `tests/test_reference_contracts.py`, `tests/test_boundary_probe_harness.py`,
     `tests/test_provider_declaration.py`, `tests/test_public_policy_wiring.py`,
     `tests/test_documentation.py`, `tests/test_catalogue_lazy_pushdown.py`, and
     `tests/test_discovery.py`.
4. Controlled `verify.py` against `RivRetrieve/verification-evidence` `main`
   (`2463e53`) passes on the final reviewed commit for:
   - `tests/test_se_smhi_recorded_public.py`
   - `tests/test_se_smhi_retrieval_recorded.py`
   - `tests/test_public_representative_source_series.py` (selected for `se_smhi`)
   - `tests/test_live_numeric_values.py` (selected for `se_smhi`)
   (and immediately prune heavy ephemeral `verify.py` subdirectories afterward
   to keep scratch disk usage minimal).
5. Independent read-only review returns `APPROVED`, PR targets `port/se-smhi`
   with neutral issue references (`Refs #1488`) and `closingIssuesReferences == []`,
   and squash merge lands cleanly on `port/se-smhi` before closing `#1488`.
