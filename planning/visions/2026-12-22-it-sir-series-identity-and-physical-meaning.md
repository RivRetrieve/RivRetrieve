# Italy (Tuscany, SIR `it_sir`): Step 3 — Series identity and physical meaning

- **Associated Effort issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1516 (this vision designates `#1516` for completion once all Step 3 public and private deliverables, controlled verification gates, and PR merges succeed; publishing this vision leaves `#1516` open)
- **Parent Program:** https://github.com/RivRetrieve/RivRetrieve/issues/361 (tracked in `#870`, which stays `- [ ] 🚧` until Step 8 merges to `main`)
- **Target branches:** `RivRetrieve/RivRetrieve` → **`port/it-sir`** (never `main`); `RivRetrieve/verification-evidence` → **`main`**
- **Prior completed Efforts:**
  - Step 1 (`#1514`, closed): `planning/visions/2026-12-21-it-sir-source-scope-and-access.md` (`62aa127e`), private collection `it_sir-access-2026-12-21-v1` (release `491730586`).
  - Step 2 (`#1515`, closed): `planning/visions/2026-12-21-it-sir-station-catalogue-and-metadata.md` (`fc275299`), public PR `#1539` merged on `port/it-sir` (`3dd910b6`), private PR `RivRetrieve/verification-evidence#288` merged on `main` (`f0bde552`, collections `it_sir-catalogue-2026-12-21-v1` release `491862345` and `it_sir-catalogue-native-2026-12-21-v2` release `491921833`).

---

## 1. Desired outcome and why it matters

Step 2 shipped `it_sir`'s Format v4 station catalogue (`223` river stations, `370` station-product pairs across `3` daily archive CSV products) with Step 3 physical facts intentionally left as `"unknown"` / `NOT_ESTABLISHED` via `generic_source_descriptions(artifact, None)`.

Step 3 establishes the exact, evidence-backed physical meaning and observation-annotation contract for `it_sir`'s three in-scope products so that:
1. Offline catalogue discovery (`rr.find(provider="it_sir", frequency="P1D", statistic="mean", ...)`) can accurately match established physical facts without over-claiming undocumented properties (such as river day boundaries, time zone, vertical datum, or `idro_h12`'s historical statistic).
2. Packaged Format v4 catalogue tables (`products.parquet`, `physical_facts.parquet`, `source_series.parquet`, `series_claims.parquet`, `provenance.json`, `croissant.json`) carry real `SourceIdentity`, `PhysicalFacts`, and `SourceDescriptions` defined by pure `@lru_cache` helpers in `series.py` and shared with future Step 4/5 parsing via `reuse_known_series`.
3. SIR's per-row `Tipo Dato` quality flags and unmeasured source slots (`@`, legacy `A`, masked `value;@`, and blank `""`) have a declared `AnnotationSchema` (`it_sir.quality`) ready for Step 4/5 retrieval and parsing.

---

## 2. Empirical findings established from retained SIR evidence

Investigation of retained Step 1/Step 2 originals (`docs/criteri_validazione.html`, `legends/legend_idro_*.html`, `witnesses/excl_idro_l_15_stazione_TOS01004005.html`, and all `6` retained CSV samples across automatic, traditional, and historical stations) plus read-only checks of `/annali-idrologici` and `archivio/dati.php` table views established:

1. **Product titles and units:**
   - `idro_p` (`discharge_daily`): legend *"Portate idrometriche medie giornaliere - Sez. C"*, CSV header `"gg/mm/aaaa";"Portata [mc/s]";"Tipo Dato"`.
   - `idro_l` (`stage_daily`): legend *"Livelli idrometrici medi giornalieri"*, CSV header `"gg/mm/aaaa";"Livello [m]";"Tipo Dato"`, `/criteri-validazione` §4.2 *"valori di altezza idrometrica media"*.
   - `idro_h12` (`stage_daily_historical`): legend *"Osservazioni idrometriche giornaliere - Sez. B, Tab. 1"* (`Trascrizione dati Annali Idrologici`), CSV header `"gg/mm/aaaa";"Livello [m]";"Tipo Dato"`. Neither SIR's portal pages nor its CSV headers state `"instantaneous"` or `"12:00"` for `idro_h12`.
2. **Temporal support & silence on day boundaries / time zone:**
   - All three CSV products emit bare calendar dates (`DD/MM/YYYY`) with no time-of-day and no time zone.
   - Section 5 of `/criteri-validazione` (*Metodologia di validazione dei dati freatimetrici*) explicitly defines groundwater *Soggiacenza media giornaliera* over `dalle ore 00:00 alle ore 24:00`, **but Section 4 (*dati idrometrici*) states no 24-hour boundary and no time zone (`CET`/`CEST` vs fixed `UTC+1` solar time)**. Do not extrapolate Section 5 groundwater text to river series.
3. **Stage vertical reference & datum:**
   - WFS `geo:cf_idrometri` and `archivio/stazione.php` publish `Zero idr. slm [m]` (`zero_idrometrico`), `/criteri-validazione` §4.2 describes comparing automated readings against direct staff-gauge readings (*"verifica dell'asta idrometrica"*), and observed `Livello [m]` values include small/negative numbers at gauges >100 m a.s.l. (`-0,01 m` at `TOS01004005` Carrara, `108 m` elevation; `10` negative values at `TOS02004011` Canevara, `105 m` elevation).
   - No named vertical datum (e.g., IGM42 / Genova 1942 / EVRF) is stated beyond generic `slm`.
4. **Observed `Tipo Dato` flags and real CSV edge cases across the 6 retained witnesses:**
   - **CSV header legend (6 documented codes):** `N` (*dato non validato*), `R` (*dato ricostruito*), `I` (*dato incerto*), `@` (*dato mancante*), `V` (*dato validato*), `P` (*dato prevalidato soggetto ad eventuali modifiche*), pointing to `/criteri-validazione`.
   - **Normal missing rows (`;;@`):** empty value with `@` (`565` rows in `TOS01004005_idro_l.csv`, `224` in `TOS01004005_idro_p.csv`, `197` in `TOS10004860_idro_p.csv`).
   - **Undocumented legacy code `'A'` on empty rows:** `93` consecutive rows in `TOS10005700_idro_p.csv` (`10/07/1968;;A` through `10/10/1968;;A`), rendered as missing (`»`) in `archivio/dati.php` (`Trascrizione dati Annali Idrologici`). `'A'` is undocumented on SIR's portal and CSV header; its meaning must **not** be invented.
   - **Anomalous `value;@` rows:** `2` rows in `TOS01004005_idro_l.csv` emit a numeric value alongside `Tipo Dato="@"` (`10/12/2008;0,00;@` and `09/01/2010;0,13;@`).
   - **Blank `Tipo Dato` (`""`) on measured rows:** `3` rows at `TOS01004005` (`01/01/2014;0,55;` and `28/08/2023;0,32;` in `idro_l`; `28/08/2023;0,473;` in `idro_p`).

---

## 3. Settled decisions

### 3.1 Series identities and `PhysicalFacts` (`series.py`)

Keep `series.py` free of network, filesystem, and runtime I/O. Because `SeriesMapping` cannot represent `EvidenceState.SOURCE_SILENT` with evidence handles or `ObservationAnnotationTable.from_slot_rows`, implement standalone `@lru_cache` helpers (`product_identity`, `product_facts`, `source_series`, `source_descriptions` — matching `bg_nimh/series.py` and `it_arpae/series.py`) shared with future Step 4/5 parsing via `reuse_known_series`.

- **Identity and coordinate contract:**
  - `products.parquet.native_id` remains `"idro_p"`, `"idro_l"`, `"idro_h12"`.
  - `source_descriptions()` emits `3` product-scoped `SourceDescription` entries (`variant=None`) with `SourceIdentity(namespace="it_sir.archivio.v1", published_id=spec.native_id, ...)` and `native_coordinate=f"archivio/download.php?IDST={spec.native_id}"`.
  - Concrete `SourceSeries.series_id` is `stable_id("it_sir", station_id, "it_sir.archivio.v1", spec.native_id)` — guaranteed distinct across all three products at the same station and consistent with `materialize_series`.

| Field | `discharge_daily` (`idro_p`) | `stage_daily` (`idro_l`) | `stage_daily_historical` (`idro_h12`) |
|---|---|---|---|
| `quantity` | `KNOWN("discharge")` | `KNOWN("stage")` | `KNOWN("stage")` |
| `source_unit` | `KNOWN("mc/s")` | `KNOWN("m")` | `KNOWN("m")` |
| `normalized_unit` | `"m3/s"` | `"m"` | `"m"` |
| `frequency` | `KNOWN("P1D")` | `KNOWN("P1D")` | `KNOWN("P1D")` |
| `statistic` | `KNOWN("mean")` | `KNOWN("mean")` | `SOURCE_SILENT` |
| `temporal_support` | `KNOWN("calendar_day")` | `KNOWN("calendar_day")` | `SOURCE_SILENT` |
| `day_definition` | `SOURCE_SILENT` | `SOURCE_SILENT` | `SOURCE_SILENT` |
| `timestamp_anchor` | `SOURCE_SILENT` | `SOURCE_SILENT` | `SOURCE_SILENT` |
| `time_zone` | `SOURCE_SILENT` | `SOURCE_SILENT` | `SOURCE_SILENT` |
| `vertical_reference` | `NOT_ESTABLISHED` | `KNOWN("gauge_zero")` | `KNOWN("gauge_zero")` |
| `vertical_datum` | `NOT_ESTABLISHED` | `SOURCE_SILENT` | `SOURCE_SILENT` |
| `clipping_axis` | `CALENDAR_DATE` | `CALENDAR_DATE` | `CALENDAR_DATE` |
| `label_time` | `None` | `None` | `None` |

- For `discharge_daily`, attach `SourceUnitCodeDefinition(provider_id="it_sir", namespace="it_sir.archivio.v1", code="mc/s", unit="m3/s", evidence=(...))` (matching `it_arpae/series.py`) so SIR's Italian `"mc/s"` spelling is explicitly grounded in `physical_facts.parquet`.
- `stage_daily_historical` (`idro_h12`) **must** keep `statistic=SOURCE_SILENT` and `temporal_support=SOURCE_SILENT` grounded in SIR's digital archive rather than inferring `"instantaneous"` / `12:00` from the `idro_h12` code name.
- Every `KNOWN` and `SOURCE_SILENT` `EvidenceFact`, `SourceIdentity`, and `SourceUnitCodeDefinition` must carry explicit `catalogue:it_sir:<fact>` provenance handles bound to retained SIR evidence in `provenance.json` (never invented URLs or undeclared handles).
- For Step 4/5 handoff: because `PhysicalFacts.time_zone` is `SOURCE_SILENT`, non-null row and annotation structural `time_zone` columns (`OBSERVATION_STRUCTURAL_SCHEMA`) will carry `"unknown"`.

### 3.2 Missing-value encoding, anomalous rows, and `AnnotationSchema` (`annotations.py`)

- Declare `IT_SIR_QUALITY_SCHEMA` (`schema_id="it_sir.quality"`, `provider_id="it_sir"`, `scope=AnnotationScope.OBSERVATION`) with a single nullable `String` field `tipo_dato` and official `reference_url="https://www.sir.toscana.it/criteri-validazione"`.
- Document SIR's six CSV-legend codes verbatim (`N`, `R`, `I`, `@`, `V`, `P`) in `tipo_dato`'s description, and explicitly state that any other observed legacy codes (such as `A` on historical *Annali* transcriptions) are preserved verbatim without inventing meanings, filtering, or ranking.
- **Authoritative row-classification & slot rules (contract for Step 3 schema/helpers and Step 4/5 parser):**
  1. **Measured rows:** Non-empty numeric value with `Tipo Dato != "@"` → admitted into `ObservationResult.data`; `tipo_dato` preserves the trimmed code verbatim, mapping blank `""` to `None`.
  2. **Standard & legacy empty rows (`;;@`, `;;A`, or any empty value):** Excluded from numeric `ObservationResult.data` and recorded as **unmeasured slots** carrying their verbatim `tipo_dato` code (or `None` if blank).
  3. **Anomalous `value;@` rows (e.g., `10/12/2008;0,00;@`, `09/01/2010;0,13;@`):** **`@` ("dato mancante") takes precedence** — excluded from numeric `ObservationResult.data` and recorded as an **unmeasured slot** carrying `tipo_dato="@"`.
  4. **Annotation construction:** Use **`ObservationAnnotationTable.from_slot_rows`** so `result.to_polars(annotations=True)` attaches `tipo_dato` to measured rows (matching `ObservationResult.data` 1:1) while `rr.annotations(result, schema="it_sir.quality")` preserves both measured rows and unmeasured slots (`@`, `A`, masked `value;@`) without altering `ObservationResult.data`.
  5. **Structural failure handling:** Missing `"gg/mm/aaaa";...` header, unparseable calendar date, non-numeric non-empty value on a non-`@` row, or malformed row structure must fail loudly via `UnsupportedSourceStructureError` / `OutcomeStatus.FAILED` (`source.unsupported_structure`).

### 3.3 Bounded Step 3 evidence collection & catalogue refresh

- **Private (`RivRetrieve/verification-evidence`, targeting `main`):**
  - Capture and publish a small bounded Step 3 collection **`it_sir-series-2026-12-22-v1`** (polite serial `>= 1.25 s`, `User-Agent: RivRetrieve`, zero `Set-Cookie` retained in receipts) containing:
    - `/annali-idrologici` and `archivio/dati.php` HTML table views (`idro_h12`, `idro_p` 1968 `'A'` rows, `idro_l`) witnessing how SIR presents historical transcriptions and missingness;
    - 2–3 additional multi-station CSV witnesses across distinct Tuscan basins/eras covering `idro_p`, `idro_l`, and `idro_h12` (to confirm uniform headers, units, decimal-comma formatting, and any additional documented flags such as `I` or `N` if observed).
  - Register `it_sir-series-2026-12-22-v1` in `inventory/collections.json` and `archive/test_bindings.py`, add Step 3 series-meaning facts/acquisitions to `declarations/it_sir/catalogue.json`, extend `verification/it_sir/catalogue.py` and `tests/source/test_it_sir_catalogue.py` to independently certify all Step 3 `PhysicalFacts`, `SourceSeries`, `products.parquet`, and annotation schema invariants, and extend `research/it-sir-source-access.md` with Step 3 findings.
  - **Merge the `verification-evidence` PR to `main` FIRST** so the refreshed packaged public catalogue pins the exact merged `verification-evidence` `main` SHA.
- **Public (`RivRetrieve/RivRetrieve`, targeting `port/it-sir`):**
  - Add `src/rivretrieve/_internal/providers/it_sir/series.py` and `annotations.py`.
  - Update `src/rivretrieve/_internal/providers/it_sir/origins.py` (including adding `series.py` and `annotations.py` entries to `CATALOGUE_BUILD_DECLARATIONS` and wiring Step 3 evidence facts) and `generate_catalogue.py` to emit real `PhysicalFacts` / `SourceDescriptions` (replacing `generic_source_descriptions(artifact, None)` and Step 2 `"unknown"` product placeholders) and align `csv_has_observations` with Section 3.2 rule 3 (excluding `@`-flagged rows even when a numeric string is present).
  - Add `tests/test_it_sir_series.py` and update `tests/test_it_sir_catalogue.py` (testing `rr.find(provider="it_sir", frequency="P1D", statistic="mean")` returns `discharge_daily` + `stage_daily` and excludes `stage_daily_historical`, while `rr.find(provider="it_sir", quantity="stage", frequency="P1D")` returns both `stage_daily` and `stage_daily_historical`).
  - Rebuild and commit the refreshed Format v4 `src/rivretrieve/_internal/providers/it_sir/catalogue/` pinned to the merged `verification-evidence` `main` SHA and a reachable public build commit SHA (preserve the build commit on merge into `port/it-sir` via regular merge commit, not squash-dropping the pinned build commit).
  - Sync generated docs (`docs/station-metadata.md`, `docs/request-policies.md`, `docs/_generated/reference-tables.md`) if affected and keep `docs/providers/it_sir.md` accurate for Step 3 without authoring Step 7 full user docs yet.

---

## 4. Scope boundaries and explicit exclusions

- **In scope:** Step 3 (`#1516`) — `series.py`, `annotations.py`, Step 3 evidence collection `it_sir-series-2026-12-22-v1`, catalogue refresh (`products.parquet`, `physical_facts.parquet`, `source_series.parquet`, `series_claims.parquet`, `provenance.json`, `croissant.json`), unit/contract/source tests, and research record extension.
- **Out of scope (deferred to later Efforts):**
  - Live HTTP retrieval, clipping, empty-response/HTTP-500 boundary handling, and parser execution (`#1517` Step 4).
  - Promoting `declaration.py` from `CatalogueOnly` to `LiveStages` and end-to-end provider integration (`#1518` Step 5).
  - Step 6 verification (`#1519`), Step 7 full user documentation & coverage map (`#1520`), and Step 8 manual final review (`#1521`).
  - Excluded products/stations established in Steps 1–2 (`idro_l_15` CAPTCHA/email form, water temperature, partner stations, `hysto=0` stations, and non-river gauges). Never submit `archivio/actions.php`.

---

## 5. Externally observable evidence of success

1. `RivRetrieve/verification-evidence` PR merged to `main` registering `it_sir-series-2026-12-22-v1` (with 100% independent fetch byte parity), updated `declarations/it_sir/catalogue.json`, Step 3 private verifier assertions, and extended `research/it-sir-source-access.md`; `archive validate` and `pytest -q` pass.
2. Controlled `verify.py --catalogue-inputs` passes (`status: "passed"`) on the final public commit SHA + merged `verification-evidence` `main` SHA across `tests/test_catalogue_origin_certification.py`, `tests/test_catalogue_descriptor.py`, and all private source tests (`test_it_sir_catalogue.py` + `test_station_metadata_sources.py`).
3. Packaged `it_sir` catalogue satisfies:
   - `rr.find(provider="it_sir", frequency="P1D", statistic="mean")` returns `discharge_daily` (`119` stations) + `stage_daily` (`203` stations) = `322` station-product pairs, excluding `stage_daily_historical`.
   - `rr.find(provider="it_sir", quantity="stage", frequency="P1D")` returns `stage_daily` (`203`) + `stage_daily_historical` (`48`) = `251` station-product pairs.
   - `physical_facts.parquet` records exact settled `KNOWN` / `SOURCE_SILENT` / `NOT_ESTABLISHED` states (including `vertical_reference="gauge_zero"` and `vertical_datum=SOURCE_SILENT` on both stage products, `statistic=SOURCE_SILENT` on `idro_h12`, and `day_definition`/`time_zone`/`timestamp_anchor=SOURCE_SILENT` on all three products).
   - `IT_SIR_QUALITY_SCHEMA` validates with plain Polars `String` dtype, verified verbatim description (including undocumented legacy `'A'` handling), and `https://www.sir.toscana.it/criteri-validazione`.
4. Public checks (`pytest`, `ruff check`, `ruff format --check`, `ty check`, `docs/scripts/metadata_fields.py --check`, `scripts/generate_reference.py --check`) and independent adversarial review pass with zero blocking issues.
5. Public PR merged into **`port/it-sir`** (never `main`), Effort `#1516` commented with a safe public handoff summary and closed (`COMPLETED`), `#870` verified still `- [ ] 🚧`, and disposable worktrees cleaned up.

---

## 6. Material risks and genuine uncertainty carried forward

- **Undocumented legacy flags beyond `'A'`:** Historical *Annali Idrologici* transcriptions across the full 223-station network may contain additional legacy codes beyond `N`/`R`/`I`/`@`/`V`/`P`/`A`. Preserving `tipo_dato` verbatim without an allowlist rejection ensures Step 4/5 will not drop or crash on unexpected legacy codes, while Step 4 multi-station probes will surface any further codes empirically.
- **Additional `value;@` anomalies or decimal/encoding quirks:** Step 3's bounded multi-station CSV sample may surface further rows combining numeric values with `@` or blank flags; the settled rule (`@` takes precedence as unmeasured slot; blank `""` on numeric rows maps to `tipo_dato=None`) handles them deterministically.
- **Upstream `docs/maintenance/provider-ports.md` alignment:** Check `origin/main` before starting Step 3 implementation in case new port-breakdown guidance merges to `main`.
