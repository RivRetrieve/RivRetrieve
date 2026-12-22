# Spain (Catalonia): ACA Internal River Basins (`es_aca`) — verification

Establish Step 6 (*Verification*) of the `es_aca` provider port: capture a
bounded set of genuine exact-request Socrata observation responses in
`RivRetrieve/verification-evidence` (`es_aca-verification-2026-12-22-v1`),
certify receipts, JSON payloads, station metadata parity, catalogue origin
rebuilds, and public-API replay (`rr.find` / `rr.pick` / `rr.fetch` via
`ReplayTransport`) through controlled `verify.py` execution across both
repositories, verify wheel and sdist packaging contents, and record the
absence of a locally available external observational benchmark for Catalonia's
internal river basins (noting the maintainer's planned manual notebook/website
spot-check prior to Step 8).

Verified completion of the Step 6 work below completes
[#1556](https://github.com/RivRetrieve/RivRetrieve/issues/1556), Step 6 of
[Program #542](https://github.com/RivRetrieve/RivRetrieve/issues/542) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 6 of the provider-port guide](../../docs/maintenance/provider-ports.md#6-verification),
[Step 1 vision](2026-12-22-es-aca-source-scope-and-access.md)
([#1551](https://github.com/RivRetrieve/RivRetrieve/issues/1551)),
[Step 2 vision](2026-12-22-es-aca-station-catalogue-and-metadata.md)
([#1552](https://github.com/RivRetrieve/RivRetrieve/issues/1552)),
[Step 3 vision](2026-12-22-es-aca-series-identity-and-physical-meaning.md)
([#1553](https://github.com/RivRetrieve/RivRetrieve/issues/1553)),
[Step 4 vision](2026-12-22-es-aca-retrieval-behavior.md)
([#1554](https://github.com/RivRetrieve/RivRetrieve/issues/1554)), and
[Step 5 vision](2026-12-22-es-aca-provider-integration.md)
([#1555](https://github.com/RivRetrieve/RivRetrieve/issues/1555)).

In `RivRetrieve/RivRetrieve`, target **`port/es-aca`** as the base branch for
all PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
target **`main`**.

## Inherited state on `port/es-aca` (`01613e4c`)

- `es_aca` is registered as a live provider (`LiveStages(stages_loader=_load_stages)`)
  in `src/rivretrieve/_internal/providers/es_aca/declaration.py` with
  `_ACA_SOCRATA_POLICY.operations = ("observations", "catalogue_capture")`
  (`1.0 s` publisher `Crawl-delay: 1` restriction, `1.15 s` / `max_in_flight=1`
  recommendation, open anonymous access `required_credentials=()`).
- Admitted scope: `4` products (`daily_discharge`, `daily_stage`,
  `5min_discharge`, `5min_stage`) across `91` `EA*` river gauging stations
  (`310` station-product pairs) spanning three Socrata views (`hprm-xuw7`
  `2000-01-01` → present; `mmzz-keb8` `1996-01-01..2009-12-31`; `9evs-b5nk`
  `2010-01-01..2019-12-31`). Socrata `3yr3-vq6y` (unresolved `1000×` unit
  anomaly), deprecated `2bwe-vgpr`, ACA SDIM `.xlsx`, river water temperature,
  and `E<digits>` reservoir stations remain explicitly excluded.
- Earliest advertised historical depths in the packaged Format v4 catalogue
  (`station_products.parquet`):
  - Daily (`daily_discharge`, `daily_stage`): `2000-01-01` (`EA004`, `EA007`,
    `EA010`).
  - 5-minute (`5min_discharge`, `5min_stage`): `1996-01-01` (`EA013`,
    `EA016_C4016`).
- Offline checks already passing on `port/es-aca` (`01613e4c`):
  `docs/scripts/metadata_fields.py --check`, `tests/test_catalogue_lazy_pushdown.py`,
  `tests/test_offline_import.py`, `tests/test_package.py`,
  `tests/test_provider_architecture_contracts.py`, and all
  `tests/test_es_aca_*.py` offline suites.

## Settled Step 6 verification plan

### 1. Retained exact-request replay collection (`RivRetrieve/verification-evidence`)

Step 4's `es_aca-retrieval-2026-12-22-v1` captured diagnostic `$limit=5`/`10`
and aggregate `count(*)` queries rather than runtime `EsAcaRequestPlanner`
URLs. Capture politely (`User-Agent: RivRetrieve`, serial `>= 1.15 s` honoring
`Crawl-delay: 1`) a dedicated small Step 6 replay collection
**`es_aca-verification-2026-12-22-v1`** (`9` serial Socrata acquisitions /
`18` members stored under a `web/` subdirectory — paired raw `.body` +
sanitized `.receipt.json` omitting `Set-Cookie`, matching the exact URLs and
query parameters emitted by `EsAcaRequestPlanner`), publish to private GitHub
Releases, verify SHA-256 byte parity via independent `archive fetch`
(immediately cleaning temporary local staging directories after verification),
register in `inventory/collections.json`, and bind its `web` subdirectory to
`maintenance/observations/es_aca/retrieval/web` under requirement
`maintenance/observations/es_aca/retrieval` in `archive/test_bindings.py`
(honoring the rule against binding an entire collection root):

1. **`hprm-xuw7` modern daily joint Q+H (`EA089`, `daily_discharge` + `daily_stage`, `2018-05-15..2018-05-20`, 1 capture):**
   verifies canonical `m3/s` and `m`, `time_zone == "unknown"`, `es_aca.quality`
   observation annotations (`nivell_qualitat`), and `cache="reuse"` offline
   round-trip with annotation parity.
2. **`hprm-xuw7` earliest daily historical reach (`EA004`, joint `daily_discharge` + `daily_stage`, `2000-01-01..2000-01-10`, 1 capture):**
   verifies genuine retrieval back to the earliest advertised daily depth
   (`2000-01-01`) across both daily products.
3. **`hprm-xuw7` parallel 1:N `daily_stage` (`EA012`, `2018-05-15..2018-05-16`, 1 capture):**
   verifies `4140593` (*Nivell riu Muga*) and `4140594` (*Nivell escala peixos*)
   remain distinct `SourceSeries` through public `rr.fetch()` / `rr.series()`.
4. **`mmzz-keb8` + `9evs-b5nk` cross-boundary 5-minute joint Q+H (`EA089`, `5min_discharge` + `5min_stage`, `2009-12-31..2010-01-01`, 2 captures):**
   verifies exact disjoint epoch routing across `2009-12-31 | 2010-01-01`,
   single continuous `_BDX` `series_id` per product, `descripcio_variable`
   stability, and `COMPLETE` inventories.
5. **`mmzz-keb8` earliest 5-minute historical reach (`EA013`, joint `5min_discharge` + `5min_stage`, `1996-01-01..1996-01-02`, 1 capture):**
   verifies genuine retrieval back to the earliest advertised 5-minute depth
   (`1996-01-01`; retry on any transient cold-query timeout before concluding
   data is unretrievable).
6. **`mmzz-keb8` off-grid clock jitter (`EA101`, `5min_discharge`, `2008-05-15`, 1 capture):**
   verifies genuine `288`-row daily parsing of clock-jittered `:01/:07/:10...`
   timestamps through public `rr.fetch()`.
7. **`9evs-b5nk` co-published conflicting duplicates (`EA026`, `5min_stage`, `2018-10-28`, 1 capture):**
   verifies verbatim source-order preservation of co-published `NQ_REV0` +
   `NQ_REV1` rows (`4652809`) alongside aligned `nivell_qualitat` annotations.
8. **`9evs-b5nk` post-2019 out-of-range tail (`EA089`, `5min_discharge`, `2022-01-01..2023-12-31`, 1 capture):**
   verifies single-probe collapsed tail returning `HTTP 200 []` →
   `OutcomeStatus.NO_MATCH` and `COMPLETE` empty inventory.

### 2. Private source certification (`RivRetrieve/verification-evidence` on `main`)

- Add `verification/es_aca/retrieval.py` (receipt integrity + JSON array body
  auditor for retained Socrata captures).
- Add `tests/source/test_es_aca_retrieval.py`
  (`@pytest.mark.governing("maintenance/observations/es_aca/retrieval")`)
  certifying every retained capture's receipt/body integrity and replaying all
  `9` captures through `es_aca`'s live stages and driver.
- Add `TestBinding` for requirement `maintenance/observations/es_aca/retrieval`
  staging `source="web"` → `target="maintenance/observations/es_aca/retrieval/web"`
  from `es_aca-verification-2026-12-22-v1` in `archive/test_bindings.py`, and
  update `tests/test_es_aca_catalogue_evidence.py` to check registration and
  bindings.
- Wire `es_aca` retrieval verification into `verify.py` and `tests/test_verify.py`:
  - Add `"es_aca_retrieval": ("es_aca", ("test_es_aca_retrieval.py",))` to
    `PRIVATE_TESTS` in `verify.py` and dispatch it when
    `"maintenance/observations/es_aca/retrieval"` is in `public_requirements`.
  - Update `tests/test_verify.py` (`PRIVATE_TESTS` key set and
    requirement-to-private-cohort dispatch assertions) so
    `pytest -q --ignore=tests/source` passes cleanly.
- Append Step 6 verification findings to `research/es-aca-source-access.md`:
  release/collection metadata, earliest historical reach (`1996-01-01` &
  `2000-01-01`), controlled `verify.py` results, and the external benchmark
  absence record (see §4 below).

### 3. Public recorded-response replay & packaging checks (`RivRetrieve/RivRetrieve` on `port/es-aca`)

- Add `tests/test_es_aca_recorded_public.py`
  (`@pytest.mark.recorded("maintenance/observations/es_aca/retrieval")`)
  replaying all `9` genuine retained captures via `ReplayTransport` through
  public `rr.find()` / `rr.pick()` / `rr.fetch()`, verifying:
  - Independently established expected `(timestamp, value)` anchor points
    derived directly from the retained raw JSON bodies, exact `series_id`,
    `facts_id`, canonical units (`m3/s`, `m`), and `time_zone == "unknown"`,
  - `es_aca.quality` annotations (`rr.annotations()` +
    `to_polars(annotations=True)`) and `cache="reuse"` round-trip parity,
  - Parallel 1:N separation (`EA012`), verbatim duplicates (`EA026`), earliest
    historical depths (`1996-01-01` at `EA013`, `2000-01-01` at `EA004`),
    `EA101` clock jitter, and post-2019 `OutcomeStatus.NO_MATCH`,
  - `run_manifest_boundary_probes` across all `4` declared `es_aca` observation
    products (`daily_discharge`, `daily_stage`, `5min_discharge`, `5min_stage`)
    backed by the genuine retained `RecordingEnvelope`s.
- Verify shared offline & distribution-packaging gates on `port/es-aca`:
  - `docs/scripts/metadata_fields.py --check`
  - `tests/test_catalogue_lazy_pushdown.py`, `tests/test_offline_import.py`,
    `tests/test_package.py`, `tests/test_provider_architecture_contracts.py`,
    `tests/test_es_aca_*.py` (`--logic-only`)
  - Existing installed-distribution packaging suites
    `tests/test_packaging_carries_catalogues.py` and
    `tests/test_station_metadata_packaging.py` (which build and verify both
    `wheel` and `sdist-wheel` artifacts, including Format v4 catalogue files
    and planted-file exclusion).

### 4. External observational benchmark status (absence recorded)

- No locally available published observational benchmark currently covers
  Catalonia's internal river basins (`es_aca` `EA*` gauges; note that
  E-STREAMS `ES_CEDEX` covers Spain's MITECO/CEDEX inter-community basins
  outside ACA's internal basins).
- Per `docs/maintenance/provider-ports.md#6-verification`, record this absence
  and its scope reason explicitly in `research/es-aca-source-access.md` and the
  Step 6 handoff on `#1556`; this absence does not block Step 6. The maintainer
  will perform manual notebook spot-checks against ACA's website prior to
  Step 8 merge.

### 5. Controlled `verify.py` certification

- Run controlled `verify.py` against clean merged revisions of `port/es-aca`
  and `RivRetrieve/verification-evidence` `main`, passing
  `--catalogue-inputs` paired with `--reviewed-declaration-sha <public_sha>`
  (enforced by `verify.py`) and selecting public tests
  `tests/test_catalogue_origin_certification.py`,
  `tests/test_es_aca_recorded_public.py`, and
  `tests/test_station_metadata_areas.py` with `-k es_aca`:
  - Public `--tests` + `-k es_aca` runs the `es_aca` origin certification,
    station-metadata area checks, and recorded public replay tests;
  - `verify.py` automatically dispatches the matching private `tests/source/`
    cohorts without `-k` filtering from `public_requirements`: `"es_aca"`
    (`tests/source/test_es_aca_catalogue.py`), `"station_metadata"` (full
    `tests/source/test_station_metadata_sources.py`), and `"es_aca_retrieval"`
    (`tests/source/test_es_aca_retrieval.py`).
- Immediately remove the six heavy ephemeral `verify.py` subdirectories
  (`cache`, `rivretrieve-environment`, `archive-environment`, `home`,
  `evidence`, `test-inputs`) after inspecting summaries/logs, retaining only
  lightweight JSON summaries and `.log` files.

## Scope exclusions (deferred to Steps 7–8)

- **Skip `tests/benchmarks/catalogue_discovery.py`** (Format v4 discovery and
  catalogue layout are unchanged).
- **Step 7 (`#1557` — User documentation):** Expanding `docs/providers/es_aca.md`
  and regenerating `docs/assets/coverage-map.png`.
- **Step 8 (`#1558` — Final review):** Manual review stop gate (including
  maintainer manual website/notebook spot-check) before merging `port/es-aca`
  to `main`.

## Evidence of completion

1. `es_aca-verification-2026-12-22-v1` (`9` acquisitions / `18` members under
   `web/`) published, SHA-256 parity verified via `archive fetch`, registered
   in `inventory/collections.json`, bound in `archive/test_bindings.py`,
   wired into `verify.py` (`PRIVATE_TESTS` + `public_requirements` dispatch)
   and `tests/test_verify.py`, and certified by `verification/es_aca/retrieval.py`
   and `tests/source/test_es_aca_retrieval.py` on `RivRetrieve/verification-evidence`
   `main` (with `archive validate` and `pytest -q --ignore=tests/source` green,
   and Step 6 findings + benchmark absence recorded in
   `research/es-aca-source-access.md`).
2. `tests/test_es_aca_recorded_public.py` (including
   `run_manifest_boundary_probes` across all `4` products) merged to
   `RivRetrieve/RivRetrieve` `port/es-aca` (**never `main`**) with all
   `--logic-only`, `ruff`, `ty`, `metadata_fields.py --check`,
   `tests/test_packaging_carries_catalogues.py`, and
   `tests/test_station_metadata_packaging.py` checks passing.
3. Controlled `verify.py` run passing against merged revisions for catalogue
   rebuild, station metadata parity, origin certification, private retrieval
   certification, and public recorded-response replay (ephemeral `verify.py`
   subdirectories cleaned).
4. Both PRs merged after independent review; `#1556` closed as `COMPLETED` with
   a safe public verification handoff while `#542` remains open and `#870`
   remains `- [ ] 🚧`. Stop at the Step 6 handoff; do not begin Steps 7–8.
