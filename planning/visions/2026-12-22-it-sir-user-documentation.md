# Italy (Tuscany, SIR) Port — Step 7: User Documentation (`it_sir`)

- **Associated Effort issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1520 (Step 7 of Program https://github.com/RivRetrieve/RivRetrieve/issues/361)
- **Target branch:** `port/it-sir` (never `main`)
- **Completion authority:** Implementing and verifying this vision on `port/it-sir` completes https://github.com/RivRetrieve/RivRetrieve/issues/1520. Leave https://github.com/RivRetrieve/RivRetrieve/issues/361 open and keep https://github.com/RivRetrieve/RivRetrieve/issues/870 at `- [ ] 🚧` until Step 8 merges to `main`.
- **Prior settled visions on `port/it-sir`:**
  - Step 1: `planning/visions/2026-12-21-it-sir-source-scope-and-access.md` (closed `#1514`)
  - Step 2: `planning/visions/2026-12-21-it-sir-station-catalogue-and-metadata.md` (closed `#1515`)
  - Step 3: `planning/visions/2026-12-22-it-sir-series-identity-and-physical-meaning.md` (closed `#1516`)
  - Step 4: `planning/visions/2026-12-22-it-sir-retrieval-behavior.md` (closed `#1517`)
  - Step 5: `planning/visions/2026-12-22-it-sir-provider-integration.md` (closed `#1518`)
  - Step 6: `planning/visions/2026-12-22-it-sir-verification.md` (closed `#1519`)

---

## 1. Objective and Context

Steps 1–6 delivered and verified the complete `it_sir` provider on `port/it-sir` (`cd43766b`), backed by five retained collections and the Step 6 EStreams `IT_TOS` verification report in `RivRetrieve/verification-evidence` (`main` `b703584`). However, `docs/providers/it_sir.md` is still a 53-line Step 2/3 catalogue-only stub (with outdated "catalogue-only stage" prose and two em dashes), `docs/README.md` does not yet link to `providers/it_sir.md`, and `README.md` uses an informal agency display name (`Regione Toscana, Servizio Idrologico Regionale (SIR)`) without a link to the Tuscany provider guide.

Step 7 expands `docs/providers/it_sir.md` into a complete, user-facing live provider guide matching RivRetrieve's shared provider-page layout and `docs/AGENTS.md` guidelines, updates `docs/README.md` and `README.md`, and adds an automated documentation test (`tests/test_it_sir_documentation.py`) verifying prose rules, offline discovery, and exact stdout parity of the documented practical example against already-retained Step 1–4 evidence (no new `verification-evidence` PR required).

---

## 2. Settled Design Decisions

### 2.1 Full Live Provider Guide (`docs/providers/it_sir.md`)
Follow `docs/AGENTS.md` and `docs/maintenance/provider-ports.md` (Step 7) strictly, reusing the shared provider-page layout (`docs/providers/it_piemonte.md`, `docs/providers/it_bolzano.md`):
- **Prose and hygiene rules:**
  - Plain, factual hydrological English aimed at a hydrologist with basic Python knowledge.
  - Zero em dashes (`\u2014`) and zero ` -- `; zero rhetorical contrastive negation; zero internal code/policy identifiers (`product_id`, `result.outcomes`, `minimum_interval_seconds`, `max_in_flight`) or internal verification/receipt mechanics in user prose.
  - Do not present a successful example as proof of continuous coverage across other stations or dates.
- **Opening summary table:**
  - Update the existing summary table to reflect live retrieval (removing "catalogue-only stage" text and replacing any em dash with a comma or hyphen).
  - Keep `Station metadata` linking to `../station-metadata.md#fields-by-provider` (without hand-duplicating the generated field glossary).
  - Keep `Request policy` directly after `Credentials` stating that SIR publishes no numeric rate limit, directing readers to `rr.policy("it_sir")`, and linking to `[Policies by provider](../request-policies.md#policies-by-provider)`.
  - Keep verbatim `CC BY-SA 4.0` licence and attribution string matching `src/rivretrieve/_internal/providers/it_sir/catalogue/provider.json` (`citation` already uses an ASCII hyphen `-`, with no em dashes).
- **Verified practical example (leading the page, mirroring `docs/providers/it_piemonte.md`):**
  - Retrieve full leap year `2024-01-01` to `2024-12-31` daily mean discharge (`quantity="discharge"`) at `TOS01004005` (*Carrara* on the *Carrione*) using `rr.find` and `rr.fetch(..., cache="bypass")`.
  - Print a short CSV preview (`.head(3)` showing `time`, `time_zone`, `value`, `unit`), row count, `result.issues`, and an `it_sir.quality` annotation summary via `rr.annotations(result, schema="it_sir.quality")` (e.g., distinct `tipo_dato` counts or values).
  - Verify the exact printed output against BOTH a live `rr.fetch` call and retained `samples/TOS01004005_idro_p.csv` (`maintenance/observations/it_sir/retrieval`).
  - Explain `time_zone="unknown"`, `cache="bypass"` / `"reuse"` / `"refresh"` (noting that `cache="reuse"` serves cached spans offline without automatic re-checks, so users wanting `P` to `V` validation updates for recent months should pass `cache="refresh"` or `cache="bypass"`), and mandatory `CC BY-SA 4.0` attribution directly beneath the output.
- **Required sections & content:**
  1. **Who measures, and who publishes:** Settore Idrologico e Geologico Regionale (SIR), Regione Toscana (including historical SIMN Pisa transfer); offline discovery code block (`rr.find`, `rr.series`, `rr.metadata`, `rr.policy("it_sir")`); network scope (`223` SIR-managed `REG-TOS`/`SIM-PI` river stations in the packaged catalogue, `218` with selectable archive series across `370` station-product pairs, `5` empty-archive stations, and explicit exclusions: partner-managed stations, `hysto=0` stations, coastal/marine/lagoon/lake/karst-cave gauges, and form/CAPTCHA-gated 15-minute stage `idro_l_15`).
  2. **What you can retrieve:** Exact required table header:
     `| Quantity filter | Source field / \`variant\` | Frequency | Statistic | Source unit | Returned unit |`
     covering all three products using SIR's published source identifiers and CSV fields (never internal `product_id` names, because `it_sir` sets `variant` to `null` for all three products):
     - `discharge` | `` `idro_p` (`Portata [mc/s]`, `119` stations) `` | `P1D` | Mean | `mc/s` | `m3/s`
     - `stage` | `` `idro_l` (`Livello [m]`, `203` stations) `` | `P1D` | Mean | `m` | `m`
     - `stage` | `` `idro_h12` (`Livello [m]`, `48` stations) `` | `P1D` | Unknown | `m` | `m`
     Explain that `it_sir` sets no `variant` selector (`variant` is `null`): on the `41` stations carrying both daily stage archives, `rr.find(provider="it_sir", quantity="stage", statistic="mean")` selects `idro_l` only, while isolating `idro_h12` uses `published_id` from `rr.series(selection)` with `rr.pick(..., series_id=...)`. Also explain that SIR's archive serves whole-record CSVs that RivRetrieve clips to the requested window, and that multi-year gaps are common across discontinuous station histories.
  3. **Source annotations:** Document the declared `it_sir.quality` observation annotation schema (`tipo_dato` codes `N`, `R`, `I`, `@`, `V`, `P`, legacy `A`, and blank `""` mapped to `null`), explaining that `@` (*dato mancante*) rows are excluded from measured `result.data` (even when a numeric value appears in the raw CSV) and preserved as unmeasured slots in `rr.annotations(result, schema="it_sir.quality")`, with a link to `https://www.sir.toscana.it/criteri-validazione`.
  4. **Time, vertical reference, and availability limits:**
     - `time_zone="unknown"` and unestablished river-day boundary (`rr.to_utc(result)` refuses `it_sir` results rather than inventing a time zone).
     - `idro_h12` (*Annali Idrologici Sez. B, Tab. 1*) leaves `statistic` and temporal support unset (`Unknown`) and therefore does not match `statistic="mean"` filters.
     - Stage products are referenced to local gauge zero (`zero_idrometrico` exposed in `rr.metadata(..., extra=True)` for `172` of `223` stations published in GeoServer WFS `geo:cf_idrometri`, `null` on the remaining `51`) without a stated vertical datum beyond generic `slm`.
     - Recent automatic records carry a ~2 to 3 month publication lag and pre-validated (`P`) status subject to revision (requests extending beyond the latest published date remain unresolved for the post-tail span, and header-only empty files remain unresolved rather than empty).
     - Concise station-metadata caveats directing readers to `rr.metadata_fields("it_sir")` and `../station-metadata.md#fields-by-provider`: `(43.0, 11.0)` placeholder coordinates masked to `null` on 3 traditional stations (`TOS10004750`, `TOS10005700`, `TOS10005710`), `0.0` missing-elevation sentinels masked to `null` while genuine negative coastal-plain elevations (e.g., `-0.23 m` at `TOS02004369` Bocca di Serchio) are preserved, and `157` of `223` stations carrying `drainage_area_km2` from GeoServer WFS `geo:cf_bacini_sottesi_2022` (leaving the upstream `TO001004731` typo for `TOS01004731` Ponte di Scandicci unmapped).
  5. **Terms and citation:** Clear English explanation of `CC BY-SA 4.0` (`https://www.sir.toscana.it/licenze`), including mandatory attribution, linking the licence, indicating modifications, and share-alike distribution for adapted material, plus a clearly labelled **Suggested citation** distinguished from SIR's verbatim attribution wording.
  6. **Sources:** Official SIR URLs checked on `2026-12-22`, packaged catalogue snapshot date (`2026-12-21`), explicit note that a successful example does not guarantee continuous coverage, and link to `RivRetrieve/verification-evidence`.

### 2.2 Navigation & `README.md` Alignment
- `docs/README.md`: Add `- [Italy (Tuscany): Regione Toscana SIR](providers/it_sir.md)` in alphabetical order directly after `Italy (Piedmont): ARPA Piemonte MeteoIdro`.
- `README.md`:
  - Update the `it_sir` table row's Agency column from `Regione Toscana, Servizio Idrologico Regionale (SIR)` to `Settore Idrologico e Geologico Regionale (SIR), Regione Toscana` (matching `provider.json` and `sir.toscana.it/licenze` without em dashes).
  - Append `See the [Tuscany provider guide](https://rivretrieve.github.io/providers/it_sir/) for catalogue scope, quality flags and limitations.` right after the `it_sir` station-count footnote.
- `mkdocs.yml`, `docs/station-metadata.md`, `docs/request-policies.md`, `docs/_generated/reference-tables.md`, and `docs/assets/coverage-map.png` require no edits (Italy is already solid green on `coverage-map.png`, and `mkdocs.yml` already lists `Italy (Tuscany, SIR): providers/it_sir.md`).

### 2.3 Automated Documentation Test (`tests/test_it_sir_documentation.py`)
Add `tests/test_it_sir_documentation.py` (mirroring `tests/test_it_piemonte_documentation.py`):
- `test_it_sir_page_prose_and_offline_discovery`: blocks `socket.socket.connect` / `connect_ex`, checks `docs/providers/it_sir.md` contains zero em dashes (`\u2014`) or ` -- `, zero forbidden internals (`product_id`, `result.outcomes`, `minimum_interval_seconds`, `max_in_flight`), the exact `"What you can retrieve"` table header, and exactly two Python code blocks; executes the selection portion of block 0 and all of block 1 offline.
- `test_it_sir_page_example_matches_retained_capture`: decorated with `@pytest.mark.recorded("maintenance/observations/it_sir/retrieval")`, replays `samples/TOS01004005_idro_p.csv` (`receipts/it-sir-csv-auto-TOS01004005-idro-p.receipt.json`) via `_envelope_from_capture(retained_evidence_root, "access", ...)` wrapped in `ReplayTransport` from `tests/test_it_sir_retrieval_recorded.py`, executes Python block 0, and asserts `stdout` equals the documented `text` output block character-for-character.

---

## 3. Repository Facts & Constraints

- No private `RivRetrieve/verification-evidence` PR is required; `tests/test_it_sir_documentation.py` reuses the already-merged `maintenance/observations/it_sir/retrieval` binding on `verification-evidence` `main` (`b703584`).
- `tests/test_documentation.py` enforces that every provider page in `BUILTIN_PROVIDER_IDS` has one `| Request policy |` row containing `` `rr.policy("it_sir")` `` and `](../request-policies.md#policies-by-provider)`, valid local links, valid Python syntax in fenced blocks, and current generated reference/metadata/policy tables.
- Keep all private originals, local paths, and internal verification steps out of public docs and PRs.

---

## 4. Observable Evidence of Success

1. `docs/providers/it_sir.md` is expanded into the complete live guide, `docs/README.md` links to `providers/it_sir.md`, `README.md` harmonizes the `it_sir` agency name and links to the Tuscany provider guide, and `tests/test_it_sir_documentation.py` is added.
2. Live check confirms the documented `TOS01004005` (`2024-01-01` to `2024-12-31`) practical example runs cleanly against `www.sir.toscana.it` and produces the exact documented output.
3. Local validation passes cleanly on the candidate commit and post-merge on `port/it-sir`:
   - `pytest --logic-only` on `tests/test_it_sir_documentation.py`, `tests/test_documentation.py`, `tests/test_reference_contracts.py`, and `tests/test_coverage_map.py`.
   - `python docs/scripts/metadata_fields.py --check`, `python scripts/generate_reference.py --check`, `ruff check tests/test_it_sir_documentation.py`, and `ruff format --check tests/test_it_sir_documentation.py`.
4. Controlled `verify.py` certification passes (`status: "passed"`) against merged `RivRetrieve/verification-evidence` `main` (`b703584` or newer) executing `tests/test_it_sir_documentation.py` (including `test_it_sir_page_example_matches_retained_capture` and private cohort `it_sir_retrieval`).
5. Independent adversarial review of the Step 7 PR passes with zero unresolved blocking findings, PR merges to `port/it-sir` (never `main`) with passing CI and `closingIssuesReferences == []`, and `#1520` is commented and explicitly closed (`COMPLETED`) only after post-merge verification on `port/it-sir`.

---

## 5. Explicit Exclusions (Deferred to Step 8)

- **Step 8 (`#1521` — *Final review*):** Manual-review stop gate, final PR from `port/it-sir` to `main`, and updating `#870`.
