# Germany (Rhineland-Palatinate) LfU RLP Wasserportal (`de_rlp`) — Step 3: Series Identity and Physical Meaning

- **Effort issue:** [RivRetrieve/RivRetrieve#1354](https://github.com/RivRetrieve/RivRetrieve/issues/1354) — **implementing and verifying this vision completes `#1354`**.
- **Parent Program:** [RivRetrieve/RivRetrieve#1302](https://github.com/RivRetrieve/RivRetrieve/issues/1302) (do **not** close `#1302` or modify its assignee).
- **Target branches:** **`port/de-rlp`** (**never `main`**) for `RivRetrieve/RivRetrieve`, and `main` for `RivRetrieve/verification-evidence`.
- **Workflow reference:** [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning) (Step 3 of 8; Step 8 `#1359` remains the manual-review stop gate).

---

## 1. Desired Outcome and Why It Matters

Upgrade the Germany (Rhineland-Palatinate) LfU RLP Wasserportal (`de_rlp`) provider port on `port/de-rlp` from its Step 2 placeholder physical facts (`unknown` / `not_established`, `admission="unsupported"`) to verified, evidence-bound **series identities**, **physical facts**, and **unit admissions** across all four REST v01 products (`PTM_Q`, `PTM_W`, `P15_Q`, `P15_W`), backed by a bounded Step 3 evidence collection in `RivRetrieve/verification-evidence` and recertified format-v3 packaged catalogue artifacts.

Completing Step 3 makes `de_rlp` offline discovery truthfully filterable and admissible (`admission="supported"` across all `552` `(station, product)` series; e.g., `rr.find(provider="de_rlp", quantity="discharge", frequency="P1D", statistic="mean")` surfaces `PTM_Q`), preserves unestablished source facts explicitly as `SOURCE_SILENT` rather than guessing them (`time_zone`, `day_definition`, `temporal_support`, `timestamp_anchor`, and `P15` `statistic`), binds per-station stage vertical datums (`DHHN2016` / `DHHN92` / `SOURCE_SILENT`) cleanly following `de_pegelonline`, and establishes the shared `series.py` contract that Steps 4 (`#1355`) and 5 (`#1356`) will reuse between catalogue publication and live observation parsing.

---

## 2. Established Baseline from Steps 1 and 2

Steps 1 (`#1352`, vision `planning/visions/2026-12-18-de-rlp-source-scope-and-access.md`) and 2 (`#1353`, vision `planning/visions/2026-12-18-de-rlp-station-catalogue-and-metadata.md`) are merged on `port/de-rlp` (`91f9b142`) and `RivRetrieve/verification-evidence` (`main`, `67fb6b57`):

- **Access route & pacing:** Anonymous HTTPS JSON/CSV via `https://restdienste.rlp-umwelt.de/webservices/lfu/v01/` (`User-Agent: RivRetrieve`; `de_rlp.restdienste` policy: `1.0 s` minimum interval, `max_in_flight=1`, `catalogue_capture`). AKSAM (`aksam-web.rlp-umwelt.de`, email-only delivery) and water temperature (`WT`, HTTP 404 on REST v01) are explicitly out of scope.
- **Published archive collections (`RivRetrieve/verification-evidence`):**
  - `de_rlp-access-2026-12-18-v1` (release `487735483`, 30 acquisitions / 60 members).
  - `de_rlp-catalogue-2026-12-18-v1` (release `487922057`, 31 acquisitions / 62 members).
  - `de_rlp-catalogue-native-2026-12-18-v1` (release `487951107`, derived `native.parquet`).
- **Certified Step 2 catalogue (`src/rivretrieve/_internal/providers/de_rlp/catalogue/`):**
  - `138` canonical gauges (`station_id = messstelleNr == str(id)`, 10-digit strings, `EPSG:25832` → `EPSG:4326`), `4` products (`PTM_Q`, `PTM_W`, `P15_Q`, `P15_W`), `552` `station_products` rows (`501` `available`: `PTM_Q` 123, `PTM_W` 126, `P15_Q` 123, `P15_W` 129; `51` `unknown`, `0` `unavailable`; `9` zero-product stations retained as `unknown`).
  - `station_metadata.parquet`: `station_name` (`messstelle`, 138 `value`), `water_body_name` (`gewaesser`, 138 `value`), `drainage_area` (138 `no_metadata`), `elevation` (`pnp_value_m` in `m`, `136` `value` [`128` `DHHN2016`, `4` `DHHN92`, `4` unstated `(-)` mapped to null datum], `2` `source_null`, station `2698070000` `88977.0` preserved verbatim and disclosed).
  - `provider.json`: `license = "CC BY 4.0"`, `citation = null`, `bulk_observations = "none"`, `CatalogueOnly` declaration.

---

## 3. Settled Series Identity and Physical Meaning Decisions

### 3.1 Source Namespace and Product Coordinates
- **Provider ID:** `de_rlp`
- **Source identity namespace:** `de_rlp.restdienste_v01`
- **Published native coordinates (`published_id`):** `PTM/Q`, `PTM/W`, `P15/Q`, `P15/W` (1:1 with `product_id`: `PTM_Q`, `PTM_W`, `P15_Q`, `P15_W`; `variant = None`).
- **No stream collapsing:** `PTM` (daily mean) and `P15` (15-minute values) remain distinct series identities.

### 3.2 Per-Product `PhysicalFacts` and `Admission` Contract

| `product_id` | `published_id` | `quantity` | `source_unit` → `normalized_unit` | `admission` (`target_unit`, `factor`, `offset`) | `frequency` | `statistic` | `clipping_axis` | `vertical_reference` | `vertical_datum` |
|---|---|---|---|---|---|---|---|---|---|
| `PTM_Q` | `PTM/Q` | `discharge` (`KNOWN`) | `m³/s` → `m3/s` (`KNOWN`) | `supported` (`m3/s`, `1.0`, `0.0`) | `P1D` (`KNOWN`) | `mean` (`KNOWN`) | `CALENDAR_DATE` | `NOT_ESTABLISHED` | `NOT_ESTABLISHED` |
| `PTM_W` | `PTM/W` | `stage` (`KNOWN`) | `cm` → `cm` (`KNOWN`) | `supported` (`m`, `0.01`, `0.0`) | `P1D` (`KNOWN`) | `mean` (`KNOWN`) | `CALENDAR_DATE` | `gauge_zero` (`KNOWN`) | Per-station from `pnp_datum`: `KNOWN("DHHN2016")` (128), `KNOWN("DHHN92")` (4), `SOURCE_SILENT` (6) |
| `P15_Q` | `P15/Q` | `discharge` (`KNOWN`) | `m³/s` → `m3/s` (`KNOWN`) | `supported` (`m3/s`, `1.0`, `0.0`) | `PT15M` (`KNOWN`) | `SOURCE_SILENT` | `SOURCE_TIMESTAMP` | `NOT_ESTABLISHED` | `NOT_ESTABLISHED` |
| `P15_W` | `P15/W` | `stage` (`KNOWN`) | `cm` → `cm` (`KNOWN`) | `supported` (`m`, `0.01`, `0.0`) | `PT15M` (`KNOWN`) | `SOURCE_SILENT` | `SOURCE_TIMESTAMP` | `gauge_zero` (`KNOWN`) | Per-station from `pnp_datum`: `KNOWN("DHHN2016")` (128), `KNOWN("DHHN92")` (4), `SOURCE_SILENT` (6) |

For all four products:
- `time_zone = EvidenceFact(state=EvidenceState.SOURCE_SILENT)`
- `day_definition = EvidenceFact(state=EvidenceState.SOURCE_SILENT)`
- `temporal_support = EvidenceFact(state=EvidenceState.SOURCE_SILENT)`
- `timestamp_anchor = EvidenceFact(state=EvidenceState.SOURCE_SILENT)`
- `label_time = None`

### 3.3 Evidence Basis and Explicit Silence Rationale
- **Native units (`cm` for `W`, `m³/s` for `Q`):**
  - Although `/service/testseite-rest` still carries unfilled template placeholders (`in [EINHEIT, z. B. cm]`, `in [EINHEIT, z. B. m³/s]`), LfU RLP's official Wasserportal documentation on `https://wasserportal.rlp-umwelt.de/auskunftssysteme/wasserstand-und-abfluss` establishes the exact native units:
    - `Wasserstand.pdf`: *"der Wasserstand W eines Gewässers gibt für einen bestimmten Standort die Höhe des Wasserspiegels über einem festen Bezugshorizont (Pegelnull, Pn) an ... Pegellatte, an der der Wasserstand in cm-Abständen abgelesen wird"*.
    - `Durchfluss.pdf`: *"der Durchfluss Q (in m³/s) ist die Wassermenge, die in einer Zeiteinheit einen Gewässerquerschnitt durchfließt"*.
    - `WQ_Muesch_2-01.1_ab20230101.pdf` (official rating curve for catalogue station `2718009400` *Müsch 2*): `W [cm]`, `Q [m³/s]`, `Q/01.1 (relativ zum Pegelnullpunkt)`.
    - `de-rlp-tageswerte-page` (already retained in Step 1): `Abfluss (m³/s)`.
    - Cross-checked numerically against `https://hochwasser.rlp.de/api/v1/index` (e.g., `2718040300` Altenahr `75 cm`, `2718009400` Müsch 2 `51 cm`).
  - `cm` normalizes to `"cm"` (identity-preserving spelling; `admission()` applies `factor = 0.01` to target unit `"m"`). `m³/s` normalizes to `"m3/s"` (`admission()` applies `factor = 1.0` to target unit `"m3/s"`).
- **Frequency & `statistic`:**
  - `PTM` is explicitly documented as **`Tagesmittel`** (*daily mean*) on `testseite-rest`, `aksam`, and `tageswerte`, with all `179,958` retained Step 2 rows (`88,852` `PTM_Q`, `91,106` `PTM_W`) timestamped `YYYY-MM-DD 00:00:00` → `frequency = "P1D"`, `statistic = "mean"`, `clipping_axis = ClippingAxis.CALENDAR_DATE`.
  - `P15` is documented as **`15-Minutenwerte`** (*15-minute values*) / **`15-Minuten-Intervallen`** on `testseite-rest`, `Infoblatt-Pegel.pdf`, and `Wasserstand.pdf`, with all `334,425` retained 14-day rows across `129` gauges strictly on `:00/:15/:30/:45` → `frequency = "PT15M"`, `clipping_axis = ClippingAxis.SOURCE_TIMESTAMP`.
  - Because *"15-Minutenwerte"* does not state whether values are instantaneous readings (*Momentanwerte*) or 15-minute averages (*15-Minuten-Mittelwerte*), `P15_Q` and `P15_W` keep `statistic = SOURCE_SILENT` (leaving unstated sub-daily statistics unknown rather than inferred, as `fi_syke/series.py` does with `SOURCE_SILENT` and `de_pegelonline`/`at_ehyd`/`si_arso` do with `NOT_ESTABLISHED`).
- **Vertical reference & per-station vertical datum (`PTM_W`, `P15_W`):**
  - Follows `de_pegelonline/series.py`: `vertical_reference = KNOWN("gauge_zero")` backed by `Wasserstand.pdf` + `testseite-rest` (*"über dem Pegelnullpunkt"*), and per-station `vertical_datum` derived from `native.parquet`'s `pnp_datum` (`128` `KNOWN("DHHN2016")`, `4` `KNOWN("DHHN92")`, `6` `SOURCE_SILENT` for the `4` unstated `(-)` gauges and `2` null-`pnp` gauges).
  - Discharge products (`PTM_Q`, `P15_Q`) leave `vertical_reference` and `vertical_datum` unset (`NOT_ESTABLISHED`).
- **`time_zone`, `day_definition`, `temporal_support`, `timestamp_anchor`, `label_time`:**
  - `testseite-rest` leaves `[Zeitbezug]` unfilled and no retained LfU RLP document explicitly names the REST v01 time zone.
  - Empirical observations (winter `2026-12-18` `P15` timestamps matching `UTC+01:00` against `hochwasser.rlp.de`'s explicit `Z` timestamps; `2026-10-25` autumn DST fall-back showing `96` rows and `0` duplicates on `2718040300` and `2544040100`; `2718040300`'s full 91-day span `2026-09-18 11:30:00` → `2026-12-18 11:15:00` containing exactly `91 × 96 = 8,736` rows) are consistent with fixed `UTC+01:00` (MEZ), **but** `P15`'s ~91-day rolling window does not cover March spring-forward and the publisher leaves `[Zeitbezug]` blank.
  - Keeping unstated temporal fields explicitly unknown (using `EvidenceState.SOURCE_SILENT` as in `fi_syke/series.py` and `bg_nimh/series.py`, consistent with `de_pegelonline` leaving unstated time zones unknown), `time_zone`, `day_definition`, `temporal_support`, and `timestamp_anchor` remain `SOURCE_SILENT` (`label_time = None`), and the empirical observations are recorded strictly in `research/de-rlp-source-access.md`.

### 3.4 Annotations, Missing Values, and Value Edge Cases
- **No observation `AnnotationSchema`:** Both REST v01 JSON and `format=csv` return only the 5 fields `(id, Station, Timestamp, Parameter, Value)` with zero per-row quality, approval, or method columns. The opaque, non-monotonic internal database `id` is not exposed as an annotation, and portal-level prose (*"Es handelt sich um ungeprüfte Rohdaten. Sie können sich nachträglich ändern."*) is not synthesized into per-row annotations.
- **Missing-value encoding (documented for Steps 4–5):** Explicit JSON `"Value": null` rows occur in `P15` (`686` in `P15_Q`, `203` in `P15_W` across the 14-day Step 2 snapshot) alongside absent timestamps (`PTM` had `0` JSON nulls over 2 years); Steps 4–5 must preserve published nulls distinctly from absent timestamps.
- **Negative values & outliers (documented for Steps 4–5):** Across all `138` official gauges, `0` negative `Q` values were observed (`PTM_Q` and `P15_Q`), while `273` negative `PTM_W` values occur (normal stages below Pegelnullpunkt plus continuous `-189..-187 cm` on `2541057900` *Idar*, not a fixed sentinel); negative stage values are preserved verbatim without sentinel filtering.

---

## 4. Implementation Scope and Deliverables

### 4.1 Private Verification Evidence (`RivRetrieve/verification-evidence` → `main`)
1. **Publish bounded Step 3 evidence collection `de_rlp-series-meaning-2026-12-18-v1`:**
   - Capture with polite serial pacing (`>= 1.2 s`, `User-Agent: RivRetrieve`) and full HTTP receipts:
     - Official Wasserportal page `https://wasserportal.rlp-umwelt.de/auskunftssysteme/wasserstand-und-abfluss` and PDFs: `Wasserstand.pdf`, `Durchfluss.pdf`, `Infoblatt-Pegel.pdf`, `WQ_Muesch_2-01.1_ab20230101.pdf`.
     - REST v01 `format=csv` witnesses for `PTM/W`, `PTM/Q`, `P15/W`, `P15/Q` (e.g., `2718040300`), verifying identical 5-column schema (`id,Station,Timestamp,Parameter,Value`) with zero extra annotation/status fields.
     - Cross-check snapshot of `https://hochwasser.rlp.de/api/v1/index` plus matching recent `restdienste` `P15/W` responses (`2718040300`, `2718009400`) confirming `cm` values and winter `UTC+01:00` empirical alignment.
   - Register in `inventory/collections.json`, run `archive validate`, and independently verify byte-identical download via `archive fetch`.
2. **Update declarations, bindings, verifier, tests, and research log:**
   - Update `declarations/de_rlp/catalogue.json` to bind the new Step 3 captures under `source.product.series_meaning_witnesses` (and wire `de_rlp-series-meaning-2026-12-18-v1` in `archive/test_bindings.py`).
   - Extend `verification/de_rlp/catalogue.py` (strictly independent — zero `rivretrieve` imports) to verify the Step 3 PDF/HTML/CSV/JSON witness hashes, URLs/schemes/hosts, exact German unit/vertical-reference phrases (`W [cm]`, `Q [m³/s]`, `Pegelnull`, `Tagesmittel`, `15-Minuten`), and 5-column payload schema.
   - Extend `tests/source/test_de_rlp_catalogue.py` and `tests/test_de_rlp_catalogue_evidence.py` to assert the recertified Step 3 `PhysicalFacts`, `Admission`, per-station `vertical_datum` (`128` `DHHN2016`, `4` `DHHN92`, `6` `SOURCE_SILENT`), `SOURCE_SILENT` `time_zone`/`P15` `statistic`, and absence of `AnnotationSchema`.
   - Append Step 3 empirical and documentary findings to `research/de-rlp-source-access.md`.

### 4.2 Public Code & Recertified Catalogue (`RivRetrieve/RivRetrieve` → `port/de-rlp`)
1. **Add `src/rivretrieve/_internal/providers/de_rlp/series.py`:**
   - Pure, I/O-free module (no network, filesystem, or runtime config access) defining `PROVIDER_ID`, `SOURCE_NAMESPACE = "de_rlp.restdienste_v01"`, `PRODUCT_SPECS`, `physical_facts(...)`, `source_series(...)`, and `build_source_descriptions(...)` (grouped by `(product_id, vertical_datum)` so `source_series.parquet` / `physical_facts.parquet` remain compact while carrying exact per-station `vertical_datum` on `PTM_W` and `P15_W`).
   - Strictly validates `station_id` (10-digit string), `product_id`, and `pnp_datum` (`"DHHN2016"`, `"DHHN92"`, or `None`), raising `FatalContractError` on unexpected values.
2. **Wire `origins.py` and `generate_catalogue.py`:**
   - Add `source.product.series_meaning_witnesses` to `_CATALOGUE_SOURCE_FACTS` (`product` / `station_product`) and register `series.py` declarations in `CATALOGUE_BUILD_DECLARATIONS`.
   - Project `products.parquet` (`frequency`, `statistic`, `unit`) from `series.py` (`PTM_Q`: `P1D`/`mean`/`m3/s`, `PTM_W`: `P1D`/`mean`/`m`, `P15_Q`: `PT15M`/`unknown`/`m3/s`, `P15_W`: `PT15M`/`unknown`/`m`).
   - Replace `generic_source_descriptions(base_artifact, None)` with `series.build_source_descriptions(...)` using each station's `pnp_datum` from `native_table`.
   - Keep `declaration.py` as `CatalogueOnly` (Steps 4–5 handle live retrieval).
3. **Recertify packaged catalogue & update docs/tests:**
   - Regenerate `src/rivretrieve/_internal/providers/de_rlp/catalogue/` via controlled `verify.py --catalogue-inputs`.
   - Regenerate `docs/_generated/reference-tables.md` (and check `docs/request-policies.md`, `docs/station-metadata.md`) if any generated table changes.
   - Add unit tests in `tests/test_de_rlp_series.py` (or expanded `tests/test_de_rlp_catalogue.py`) covering all 4 products' `PhysicalFacts`, `Admission` factors (`0.01` for `cm → m`, `1.0` for `m³/s → m3/s`), per-station `vertical_datum` (`DHHN2016`, `DHHN92`, `SOURCE_SILENT`), `SOURCE_SILENT` temporal/P15-statistic fields, `facts_id` stability, negative validation checks, and public offline `rr.find(...)` discovery queries.

### 4.3 Explicit Exclusions & Hard Invariants
- **Deferred to later steps:**
  - Step 4 (`#1355`): Request planning, rolling-window bounds, 500k-row/120s caps, error/empty-response rules, `fetch.py` and `parse.py`.
  - Step 5 (`#1356`): `LiveStages` wiring in `declaration.py` and end-to-end live retrieval.
  - Steps 6–8 (`#1357`–`#1359`): Live verification, final docs/benchmarks, manual review to `main`.
- **Hard invariants:**
  - Every `RivRetrieve/RivRetrieve` PR targets **`port/de-rlp`**, never `main`.
  - Never commit `native.parquet`, raw retained capture bodies/receipts, private correspondence, or local filesystem paths into the public `RivRetrieve` repository, public PRs, or public issues.
  - Never include `Closes`/`Fixes`/`Resolves` keywords in PR titles, bodies, commit messages, or merge payloads; close `#1354` manually only after post-merge verification on both target branches.
  - No external agency correspondence without explicit maintainer authorization.

---

## 5. Externally Observable Evidence of Success

1. **Private archive & verification (`RivRetrieve/verification-evidence`, merged to `main`):**
   - `de_rlp-series-meaning-2026-12-18-v1` published, registered in `inventory/collections.json` (`archive validate` passes), and verified byte-identical via independent `archive fetch`.
   - `declarations/de_rlp/catalogue.json`, `archive/test_bindings.py`, `verification/de_rlp/catalogue.py`, `tests/source/test_de_rlp_catalogue.py`, `tests/test_de_rlp_catalogue_evidence.py`, and `research/de-rlp-source-access.md` updated and passing offline evidence tests.
2. **Public implementation & recertified catalogue (`RivRetrieve/RivRetrieve`, merged to `port/de-rlp`):**
   - Controlled `verify.py --catalogue-inputs` passes end-to-end on final committed SHAs of both repositories (`private-source-tests` + `test_catalogue_origin_certification.py -k de_rlp` + `test_station_metadata.py` green).
   - Offline public API checks on merged `port/de-rlp` confirm:
     - `rr.find(provider="de_rlp", quantity="discharge", frequency="P1D", statistic="mean")` admits all `138` `PTM_Q` series (`admission="supported"`, `source_unit="m³/s"`, `normalized_unit="m3/s"`, `unit="m3/s"`; `station_products.parquet` retains `123` `available`, `15` `unknown`, `0` `unavailable`).
     - `rr.find(provider="de_rlp", quantity="stage", frequency="P1D", statistic="mean")` admits all `138` `PTM_W` series (`admission="supported"`, `source_unit="cm"`, `normalized_unit="cm"`, `unit="m"`, `vertical_reference="gauge_zero"`, per-station `vertical_datum`: `128` `DHHN2016`, `4` `DHHN92`, `6` `source_silent`; `station_products.parquet` retains `126` `available`, `12` `unknown`, `0` `unavailable`).
     - `rr.find(provider="de_rlp", frequency="PT15M")` admits all `138` `P15_Q` and `138` `P15_W` series (`276` total) with `statistic_state="source_silent"`, `admission="supported"`, and stage `vertical_reference="gauge_zero"` + per-station `vertical_datum` on `P15_W` (`station_products.parquet` retains `123` `available` for `P15_Q` and `129` `available` for `P15_W`).
     - All `552` `(station, product)` series have `admission="supported"`, `time_zone_state="source_silent"`, `day_definition_state="source_silent"`, `temporal_support_state="source_silent"`, `timestamp_anchor_state="source_silent"`.
   - Full `pytest --logic-only`, `ruff check`, `ruff format --check`, `ty check`, `scripts/generate_reference.py --check`, and `docs/scripts/metadata_fields.py --check` pass cleanly.
3. **Review, tracking, and handoff:**
   - Independent review approves both PRs before merge; CI passes with `closingIssuesReferences == []`.
   - Tracking issue `#870` updated (`Step 3 #1354 complete; ready for Step 4 #1355`, keeping `- [ ] 🚧`), safe public completion summary posted on `#1354`, `#1354` closed as `COMPLETED`, `#1302` left `OPEN`, disposable worktrees/branches cleaned up, and retained `port/de-rlp` checkout fast-forwarded cleanly for `/grill-me 1355`.

---

## 6. Remaining Uncertainties and Open Implementation Choices

- **Unfilled `[Zeitbezug]` and March DST spring-forward:** If LfU RLP later fills in `[Zeitbezug]` on `/service/testseite-rest` (or when a March spring-forward `P15` capture is observed), `time_zone` can be revisited in a future follow-up without breaking `series_id` or `product_id`.
- **Internal implementation choices left to the implementing agent:** Exact helper layout and dataclass structure inside `series.py`, exact evidence-fact key naming in `origins.py` / `declarations/de_rlp/catalogue.json`, exact multi-station witness selection for `de_rlp-series-meaning-2026-12-18-v1`, and whether Step 3 unit tests live in a dedicated `tests/test_de_rlp_series.py` or extend `tests/test_de_rlp_catalogue.py`.
