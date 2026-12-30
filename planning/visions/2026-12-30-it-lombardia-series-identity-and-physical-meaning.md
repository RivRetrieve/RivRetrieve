# Italy (Lombardy) `it_lombardia` — Step 3: Series identity and physical meaning

- **Program:** [RivRetrieve/RivRetrieve#1305](https://github.com/RivRetrieve/RivRetrieve/issues/1305) (tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Effort issue:** [RivRetrieve/RivRetrieve#1695](https://github.com/RivRetrieve/RivRetrieve/issues/1695) (*Italy (Lombardy) port: 3. Series identity and physical meaning*)
- **Completion scope:** Verified completion of the Step 3 deliverables below completes Effort `#1695` (marking `#1695` closed only); publishing this vision alone does not. Program `#1305` remains open and `#870` remains `- [ ] 🚧` until Step 8 final review and merge to `main`.
- **Target branches:**
  - `RivRetrieve/RivRetrieve`: **`port/it-lombardia`** (never `main`; zero shared-engine edits). `port/it-lombardia` currently stands at `fdef00f6e441bb6922b4b047506e590487e74ca2` (Step 1 vision PR `#1703`); Step 2 (`#1694`) has not landed yet, so `src/rivretrieve/_internal/providers/it_lombardia/` does not exist yet.
  - `RivRetrieve/verification-evidence`: **`main`** (currently at `1c638df85b8a901d6d0733f7a67434930f11d634`, PR `#320`).
- **Prior completed Effort:**
  - Step 1 (`#1693`, closed): [planning/visions/2026-12-30-it-lombardia-source-scope-and-access.md](2026-12-30-it-lombardia-source-scope-and-access.md) (PR `#1703`), `RivRetrieve/verification-evidence#320` (`it_lombardia-access-2026-12-30-v1`, release `504303495`, `research/it-lombardia-source-access.md`).
- **Reference guides:** Follow [Step 3 of the provider-port guide](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning), [Use a dedicated port branch](../../docs/maintenance/provider-ports.md#use-a-dedicated-port-branch), [Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine), and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

---

## 1. Objective and Why It Matters

Establish and verify the faithful `SourceIdentity`, `PhysicalFacts`, unmeasured-slot sentinel rules, observation `AnnotationSchema`s, and pure offline Socrata row-parsing contract for `it_lombardia` so Step 2 (`#1694` catalogue build) and Steps 4–5 (`#1696`/`#1697` multi-table SoQL retrieval and integration) build on one shared, evidence-backed semantic module.

Live semantic probes on `2026-12-30` across all `~84M` rows of ARPA Lombardia's seven Socrata observation tables plus ARPA Lombardia's official attached quality-code dictionaries (`codici_qualità_livello_idrometrico.csv`, `codici_qualità.csv`, and `view_647i-nhxk.json` column legends) uncovered a major hydrological data-quality trap:

- Across the six validated historical tables, **~1.6 million rows** carrying missing, unrecorded, out-of-range, or operator-anomalous status codes (`stato ∈ {151, 152, 155, 160, 201, 202, 255}` — including **`589,379` discharge rows** with `stato = 160` *Fuori scala*) carry **`valore = 0` / `0.0`** (`min_valore = 0, max_valore = 0`). Naive numeric parsing would inject ~1.6M fake zeroes, turning out-of-rating-curve flood peaks into `0.0 m³/s`.
- Across live `647i-nhxk`, all **`27,027` `stato = "NA"`** hydrometric rows carry **`valore = -999`** (whereas the Socrata column legend documents `-9999 = dato mancante`, and genuine `stato = "VA"` stage readings reach `-1620 cm`).

This Step 3 vision settles the exact series separation, `PhysicalFacts`, unmeasured-slot masking via `ObservationAnnotationTable.from_slot_rows`, and verbatim preservation rules so no fake zeroes, sentinel values, or unverified statistical claims ever enter `ObservationResult.data`.

---

## 2. Empirical Evidence Verified Live (`2026-12-30`; Retain in Step 3)

1. **Official quality-code dictionaries:**
   - Stage archives (`xubc-puka`, `gsyu-uxt3`, `3e8b-w7ay`) attach `codici_qualità_livello_idrometrico.csv` (e.g., `https://www.dati.lombardia.it/api/views/3e8b-w7ay/files/48d27e45-cf96-4f51-811f-656ea5dd8336?download=true`); discharge archives (`3iu8-z7xf`, `rdbp-83r6`, `ujnt-2rtf`) attach `codici_qualità.csv` (e.g., `https://www.dati.lombardia.it/api/views/ujnt-2rtf/files/6d78e4c2-6be0-4e0c-8a28-3ef22dd974b8?download=true`). Both CSVs are byte-identical 43-row semicolon-delimited dictionaries.
   - Live `647i-nhxk` embeds column legends directly in `view_647i-nhxk.json` (already retained in `it_lombardia-access-2026-12-30-v1`):
     - `Valore`: `-9999 = dato mancante` (plus wind-only codes `777`/`7777`/`888`/`8888`)
     - `idOperatore`: `1: Valore medio`, `3: Valore massimo`, `4: Valore cumulato (per la pioggia)`
     - `Stato`: `VA, VV = dato valido`; `NA, NV, NC = dato invalido`; `NI = dato incerto`; `ND = dato non disponibile`.
2. **Validated archive `stato` and `valore` distributions (full-table `GROUP BY stato` across all 6 tables):**
   - **Zero-placeholder / missing / invalid codes (`min_valore = 0`, `max_valore = 0` across every table where present):**
     - `151` (*Dato mancante*): `16,647` (`xubc`), `900` (`gsyu`), `2,078` (`3e8b`), `45,263` (`3iu8`), `741` (`rdbp`), `3,638` (`ujnt`).
     - `152` (*Dato sospetto da automatico: da verificare*): `18,992` (`xubc`), `7,773` (`gsyu`).
     - `155` (*codice da cancellare*): `67` (`xubc`), `82` (`gsyu`), `6` (`3iu8`), `81` (`rdbp`).
     - `160` (*Fuori scala*): `12,146` (`xubc`), `414` (`3e8b`), `163,071` (`3iu8`), `179,015` (`rdbp`), `247,293` (`ujnt`).
     - `201` (*Dato non registrato*): `347,560` (`xubc`), `84,905` (`gsyu`), `2,582` (`3e8b`), `99,688` (`3iu8`), `58,815` (`rdbp`), `11,791` (`ujnt`).
     - `202` (*Dato anomalo da operatore*): `70,241` (`xubc`), `27,157` (`gsyu`), `146,487` (`3e8b`), `14,978` (`3iu8`), `16,016` (`rdbp`), `48,331` (`ujnt`).
     - `255` (*Dato non presente in database*): `1` (`xubc`), `1` (`ujnt`).
     - Related dictionary codes `161` (*portata invalida per fenomeni di rigurgito idraulico*) and `254` (*Tabella di conversione non disponibile*) currently have `0` rows across all 6 tables.
   - **Dry-bed zero (`7` — *Alveo in asciutta*):** `22,007` (`xubc`), `89,597` (`gsyu`), `60,048` (`3e8b`), all `0 cm` — genuine dry-riverbed stage reading, not a missing-data placeholder.
   - **Real-valued quality codes:** `1` (good recorded), `2` (processed/reconstructed), `30` (irregular intervals), `60` (`gsyu` `44..48 cm`), `70` (estimated), `77` (station-correlated), `82` (linearly interpolated), `83` (`gsyu` `-155..-63 cm`), `130` (rough estimate), `140` (to be verified), and `149` (below detection threshold, carrying real values `-57..151 cm` / `1.869..65.481 m³/s`).
   - **Verbatim numeric extremes under valid codes:** Stage reaches `-862..1066 cm` (`stato="1"`); discharge includes rare small negative values (`min=-1.188 m³/s` in `rdbp-83r6` under `stato="1"`).
3. **Live `647i-nhxk` distributions (`80` active stage + `35` active discharge sensors):**
   - `100%` of all `3,547,943` live hydrometric rows carry `idoperatore = "1"` (*Valore medio*).
   - `stato = "VA"`: `2,560,731` stage rows (`-1620..1300 cm`), `960,185` discharge rows (`-0.105..549.437 m³/s`).
   - `stato = "NA"`: `14,136` stage rows and `12,891` discharge rows — **100% have `min_valore = -999, max_valore = -999`**.
   - `32` of the `35` active discharge sensors currently report in `647i-nhxk` (`10802` *Caslino d'Erba*, `22079` *Costa Masnaga Lambrugo*, and `22528` *Cernobbio Ponte Nuovo* currently have `0` rows in `647i-nhxk`).
4. **Fixed CET (`+01:00`, `"ora solare"`) and period-ending timestamps:**
   - All 6 archive `data` column descriptions state `(CET)` and all 7 dataset descriptions state `"ora solare"` and period-ending timestamps (`"si riferisce alla fine dell'intervallo di misura"` / `"ottenute fino all'orario indicato"`).
   - Live probes across spring-forward (`2024-03-31`, `3e8b-w7ay` sensor `8394`) and fall-back (`2024-10-27` `3e8b-w7ay` `8394`; `2026-10-25` `647i-nhxk` `10805`) DST nights returned `25` continuous 10-min timestamps (`00:00`..`04:00`), proving zero skipped or duplicated hours.
5. **Mixed 5-min / 10-min cadence & 1:1 sensor mapping:**
   - In `647i-nhxk`, `76` active stage sensors report at `10-min` (`~29.5k–30.8k` rows) while `4` urban/flashy stage sensors (`3118`, `22307`, `22324`, `30523`) report at `5-min` (`~61.4k–61.5k` rows).
   - Lainate SP 109 discharge (`22525`) is **5-min in `ujnt-2rtf` (`2021–2026`)** but **10-min in `647i-nhxk` (`2026`)**. Pre-2011 archives also contain `stato = 30` (*Letture a intervalli di tempo irregolari*).
   - Every active station has strictly `1` stage sensor (`80/80`) and at most `1` discharge sensor (`35/80`); `GROUP BY data HAVING count(*) > 1` returned `0` duplicate timestamps on `22511` (`ujnt-2rtf`) and `8546` (`3e8b-w7ay`).
6. **Stage vertical reference & datum:**
   - Historical stage descriptions explicitly state `"in cm rispetto allo zero idrometrico convenzionale"` (`vertical_reference = KNOWN("gauge_zero")`), while publishing no geodetic datum for gauge zero (`vertical_datum = SOURCE_SILENT`).

---

## 3. Settled Design Decisions & Contracts

### 3.1 Four Separate Products / `variant`s (`1:1` per `(station_id, product_id)`)

Expose validated historical archives and operational rolling live `647i-nhxk` as **4 separate products / `variant`s** (matching `it_piemonte`, `it_arpae`, and `fr_hydroportail`):

| `product_id` / `variant` | Source tables | Active stations | `quantity` | `source_unit` → `normalized_unit` | `statistic` |
| --- | --- | ---: | --- | --- | --- |
| `stage_validated` | `xubc-puka`, `gsyu-uxt3`, `3e8b-w7ay` | `72` *(in `3e8b-w7ay`; full archive union reconciled in Step 2)* | `stage` | `cm` → `cm` (engine converts to `m`) | `SOURCE_SILENT` |
| `stage_live` | `647i-nhxk` | `80` | `stage` | `cm` → `cm` (engine converts to `m`) | `KNOWN("mean")` |
| `discharge_validated` | `3iu8-z7xf`, `rdbp-83r6`, `ujnt-2rtf` | `35` | `discharge` | `m3/s` → `m3/s` | `SOURCE_SILENT` |
| `discharge_live` | `647i-nhxk` | `35` (`32` currently reporting) | `discharge` | `m3/s` → `m3/s` | `KNOWN("mean")` |

- Separating `*_validated` from `*_live` preserves the validation boundary, avoids mixing incompatible `stato` code systems (`1..255` vs `VA`/`NA`) and `idoperatore` schemas, keeps the ~5–17 month upstream archive-to-live gap transparent, and prevents silent overlap conflicts when future semiannual archive batches catch up to `647i-nhxk`.
- `SourceIdentity`: `namespace="it_lombardia.socrata.v1"`, `origin="mapping"`, distinct `published_id` per product (e.g., `stage_validated`, `stage_live`, `discharge_validated`, `discharge_live`), `variant=product_id`, `series_id=stable_id(PROVIDER_ID, station_id, namespace, published_id)`. Construct `PhysicalFacts` directly (matching `it_sir`/`it_piemonte`/`it_arpae`, because `SeriesMapping.physical_facts()` only emits `KNOWN` or `NOT_ESTABLISHED` and cannot express `EvidenceState.SOURCE_SILENT`), populate `EvidenceFact.evidence` and `SourceIdentity.evidence` with Step 2-compatible `catalogue:it_lombardia:source.*` handles (including on `SOURCE_SILENT` facts as in `it_sir/series.py`, noting `facts_id` stabilizes once Step 2 binds `origins.py`), and reuse `reuse_known_series` from `rivretrieve._internal.source_series` when resolving series during parsing.

### 3.2 Complete `PhysicalFacts` Contract

For all 4 products (content-addressed `facts_id = stable_id(facts.model_dump_json(exclude={"facts_id"}))`):

- **`quantity`:** `KNOWN("stage")` or `KNOWN("discharge")`.
- **`source_unit` / `normalized_unit`:**
  - Stage: `source_unit = KNOWN("cm")`, `normalized_unit = "cm"` (shared engine converts `cm` → `m`).
  - Discharge: `source_unit = KNOWN("m3/s")`, `normalized_unit = "m3/s"` (canonical unit).
- **`frequency`:** `EvidenceState.NOT_ESTABLISHED` (`unknown` at product level, matching `it_arpae`) across all 4 products due to mixed 5-min/10-min sensors, per-sensor cadence change (`22525`), and historical `stato=30` irregular intervals. Do not split 5-min vs 10-min products.
- **`statistic`:**
  - `stage_live` & `discharge_live`: `KNOWN("mean")` (evidenced by `view_647i-nhxk.json` `idOperatore` legend `1: Valore medio` and `100%` `idoperatore="1"` across live hydrometric rows).
  - `stage_validated` & `discharge_validated`: `EvidenceState.SOURCE_SILENT` (archive tables omit `idoperatore` and do not state `"media"` in view metadata; stays `SOURCE_SILENT` unless Step 3 verification uncovers an explicit official ARPA Lombardia archive statement).
- **Temporal facts (all 4 products):**
  - `temporal_support = KNOWN("interval")`
  - `timestamp_anchor = KNOWN("end")`
  - `time_zone = KNOWN("+01:00")` (fixed CET / `"ora solare"`, DST-verified)
  - `day_definition = EvidenceState.NOT_ESTABLISHED`
  - `clipping_axis = ClippingAxis.SOURCE_TIMESTAMP`
  - `label_time = None`
- **Vertical reference & datum:**
  - Stage (`stage_validated`, `stage_live`): `vertical_reference = KNOWN("gauge_zero")`, `vertical_datum = EvidenceState.SOURCE_SILENT`.
  - Discharge (`discharge_validated`, `discharge_live`): both `EvidenceState.NOT_ESTABLISHED` (not applicable).

### 3.3 Observation `AnnotationSchema`s, Unmeasured-Slot Masking, and Pure Parsing Contract

Declare two observation `AnnotationSchema`s (`AnnotationScope.OBSERVATION`) with plain Polars types, verified descriptions (no placeholders), and official `https://www.dati.lombardia.it/...` `reference_url` links:

1. **Validated archive schema (e.g., `it_lombardia.validated_observation`, used by `stage_validated` and `discharge_validated`):**
   - Column: `stato: pl.String` (official ARPA Lombardia quality code defined in `codici_qualità_livello_idrometrico.csv` / `codici_qualità.csv`).
   - **Unmeasured slots (`measured=False`, excluded from `ObservationResult.data`, preserved via `ObservationAnnotationTable.from_slot_rows`):**
     - `stato ∈ {"151", "152", "155", "160", "161", "201", "202", "254", "255"}` (empirically `min=0, max=0` across ~1.6M placeholder rows, plus dictionary invalid/missing-rating-curve codes `161`/`254`) OR null/missing `valore`.
   - **Measured observations (`measured=True`, preserved in `ObservationResult.data` + `stato` annotation):**
     - `stato = "7"` (*Alveo in asciutta*, dry riverbed `0 cm`) and all real-valued quality codes (`1`, `2`, `30`, `60`, `70`, `77`, `82`, `83`, `130`, `140`, `149`, etc. — no quality-code ranking). Preserve negative stage (`-862 cm`) and rare small negative discharge (`-1.188 m³/s` under `stato="1"`) verbatim.
   - Do not alter `ObservationResult.data` with annotation columns, create stream variants for `stato` codes, or emit per-row informational quality-code issues.

2. **Operational live schema (e.g., `it_lombardia.live_observation`, used by `stage_live` and `discharge_live`):**
   - Columns: `stato: pl.String` (`VA`/`VV`/`NA`/`NV`/`NC`/`ND`/`NI`) and `idoperatore: pl.String` (`1: Valore medio`, per `view_647i-nhxk.json`, `reference_url="https://www.dati.lombardia.it/d/647i-nhxk"`).
   - **Unmeasured slots (`measured=False`, via `ObservationAnnotationTable.from_slot_rows`):**
     - `stato ∈ {"NA", "NV", "NC", "ND"}` (all `27,027` live `NA` rows carry `-999`), OR `valore == -9999` (documented missing sentinel in legend), OR null/missing `valore`.
     - **Critical safeguard:** Do **not** blindly mask `valore == -999` on `stage_live` when `stato == "VA"` (or `"VV"`/`"NI"`), because genuine negative Po-basin stage reaches `-1620 cm` under `stato = "VA"`. On `discharge_live`, `-999` is strictly unphysical, so masking `stato ∈ {"NA", "NV", "NC", "ND"}` or `valore ∈ {-999, -9999}` is safe.
   - **Measured observations (`measured=True`):** `stato ∈ {"VA", "VV", "NI"}` with valid finite `valore`; preserve negative stage (`-1620 cm`) and rare small negative discharge (`-0.105 m³/s`) verbatim.
   - **Structural enforcement:** Because `*_live` declares `statistic = KNOWN("mean")`, any live row carrying `idoperatore != "1"` (e.g. `3` max or `4` cumulative) must fail closed with `UnsupportedSourceStructureError` (`source.unsupported_structure`) rather than silently mislabeling a non-mean observation as `mean`.

3. **Pure offline row parsing (in `src/rivretrieve/_internal/providers/it_lombardia/series.py`):**
   - Define `PROVIDER_ID = "it_lombardia"` locally in `series.py` / `__init__.py` (do not import from `.plugin` until Step 2 adds `plugin.py`).
   - Parse naive Socrata `floating_timestamp` strings (`YYYY-MM-DDTHH:MM:SS.fff` / ISO-8601 without offset) with explicit `time_zone="+01:00"`. Because Socrata `/resource/<id>.json` omits keys whose SQL value is `NULL` on a per-row basis, treat an omitted or `null` `valore` key as an unmeasured slot (`measured=False`), while failing closed with `UnsupportedSourceStructureError` on omitted/null `idsensore` or `data` (and omitted/null `idoperatore` or `idoperatore != "1"` on `*_live`), invalid timestamps, non-finite/non-numeric `valore` tokens, or malformed row structures.
   - Reuse `reuse_known_series` and emit native rows + `ObservationAnnotationTable.from_slot_rows` tables cleanly separated from network/fetch logic so Step 4/5 `LiveStages` parsing can call these helpers directly without duplication.

---

## 4. Deliverables & Sequencing

### Phase A — `RivRetrieve/verification-evidence` (PR to `main`, independently reviewed & merged first)

1. **Retain and verify bounded Step 3 semantic evidence collection** (`it_lombardia-series-2026-12-30-v1` or dated at execution time; validated with `archive validate` and independent `archive fetch` SHA-256 byte-parity check, deleting temporary staging directories immediately afterward) covering:
   - Both official attached CSVs (`codici_qualità_livello_idrometrico.csv` from `3e8b-w7ay` and `codici_qualità.csv` from `ujnt-2rtf`), confirming byte-identity;
   - Full-table `GROUP BY stato` (`count(*)`, `min(valore)`, `max(valore)`) witnesses across all 6 historical tables (`xubc-puka`, `gsyu-uxt3`, `3e8b-w7ay`, `3iu8-z7xf`, `rdbp-83r6`, `ujnt-2rtf`);
   - Live `647i-nhxk` `GROUP BY stato,idoperatore` witnesses for active stage (`80`) and discharge (`35`) sensors proving `100%` `idoperatore="1"` and `100%` `-999` on `NA` rows;
   - DST continuity witnesses (`2024-03-31` & `2024-10-27` on `3e8b-w7ay` sensor `8394`; `2026-10-25` on `647i-nhxk` sensor `10805`);
   - Mixed 5-min / 10-min cadence witnesses (`30523`/`22525` on `3e8b-w7ay`, `ujnt-2rtf`, `647i-nhxk`, plus per-sensor `647i-nhxk` counts for active stage & discharge) and duplicate-timestamp witnesses (`22511` `ujnt-2rtf`, `8546` `3e8b-w7ay`).
2. **Extend `research/it-lombardia-source-access.md`:** Append a Step 3 section documenting all empirical `stato`/`idoperatore` tables, a complete audit of all `43` rows in `codici_qualità*.csv` (confirming whether any additional zero-row unavailable codes such as `141`/`153` belong in the unmeasured-slot set alongside `151`/`152`/`155`/`160`/`161`/`201`/`202`/`254`/`255`), `PhysicalFacts` decisions, unmeasured-slot masking rationale, verbatim negative-discharge and dry-bed (`stato=7`) findings, DST proof, cadence findings, and Step 2/4 handoff notes.
3. **Register collection in `inventory/collections.json`**, pass `archive validate` and `pytest -q`, obtain independent review, and merge into `main`.

### Phase B — `RivRetrieve/RivRetrieve` (PR to `port/it-lombardia`, never `main`, independently reviewed)

1. **`src/rivretrieve/_internal/providers/it_lombardia/__init__.py` and `series.py`:**
   - Implement the 4 product specifications (`PhysicalFacts`, `SourceIdentity`, `SourceSeries`), both observation `AnnotationSchema`s, `reuse_known_series` integration, and pure offline Socrata row-parsing + `ObservationAnnotationTable.from_slot_rows` helpers.
   - **Do NOT add `plugin.py` or packaged `catalogue/*` artifacts in Step 3** (preserving marker-gated provider discovery so all existing discovery, catalogue, metadata, and packaging tests stay green until Step 2 `#1694` builds the Format v4 catalogue and adds `plugin.py` with `CatalogueOnly()`).
2. **`tests/test_it_lombardia_series.py`:**
   - Comprehensive offline unit & contract tests covering:
     - All 4 products' `PhysicalFacts`, content-addressed `facts_id`, `admission(facts)` & shared unit conversion (`cm` → `m`, `m3/s` → `m3/s`), and `reuse_known_series` identity stability;
     - Validated archive unmeasured-slot masking (`151`, `152`, `155`, `160`, `161`, `201`, `202`, `254`, `255`, null `valore`) via `from_slot_rows` (`measured=False`, excluded from `ObservationResult.data`, preserved in annotations) vs measured `stato="7"` (dry bed `0 cm`), `1`/`2`/`30`/`60`/`70`/`77`/`82`/`83`/`130`/`140`/`149`, negative stage (`-862 cm`), and rare negative discharge (`-1.188 m³/s`);
     - Live `647i-nhxk` unmeasured-slot masking (`NA`/`NV`/`NC`/`ND`, `-9999`, null `valore`), preserving genuine `-999 cm` on `stage_live` when `stato="VA"`, preserving `-0.105 m³/s` on `discharge_live` when `stato="VA"`, and failing closed with `UnsupportedSourceStructureError` on `idoperatore != "1"`;
     - Fixed `+01:00` timestamps across spring-forward and fall-back DST nights, plus fail-closed `UnsupportedSourceStructureError` on malformed timestamps, missing columns, or non-finite values.
3. **Verification:**
   - Pass `ruff format --check`, `ruff check`, `ty check src/rivretrieve/_internal/providers/it_lombardia`, `uv run pytest --logic-only tests/test_it_lombardia_series.py tests/test_provider_architecture_contracts.py tests/test_package.py`, obtain independent review, and merge into `port/it-lombardia`.
4. **Public handoff:** After both Phase A (`verification-evidence` `main`) and Phase B (`RivRetrieve` `port/it-lombardia`) are merged and verified, post a concise safe public summary on `#1695` with PR links and mark `#1695` closed. Confirm `#1305` stays open and `#870` stays `- [ ] 🚧`.

---

## 5. Scope Boundaries, Exclusions & Remaining Open Details

- **Explicit exclusions (deferred to Steps 2, 4–8):**
  - No `plugin.py`, `catalogue_build.py`, `generate_catalogue.py`, packaged Format v4 `catalogue/*`, or `declarations/it_lombardia/station_metadata.json` (Step 2 `#1694`, which will import `it_lombardia/series.py` directly).
  - No SoQL request planner, multi-table routing, pagination, `PublisherServicePolicy`, or live integration (`fetch.py`, `parse.py`, `config.py` — Steps 4–5 `#1696`/`#1697`).
  - No shared-engine edits outside `src/rivretrieve/_internal/providers/it_lombardia/`.
  - No user docs or `README.md` changes (Step 7 `#1699`).
- **Open to implementation:**
  - Exact Python helper/dataclass names and internal function signatures in `series.py`, provided they cleanly serve both Step 2 catalogue publication and Step 4–5 `LiveStages` parsing (`reuse_known_series`, `from_slot_rows`).
  - Handling of null/empty or undocumented `stato` codes on `*_validated` and `*_live` (fail closed vs preserve as annotation) and whether a lightweight source-verification test in `RivRetrieve/verification-evidence` is added in Step 3 or combined with Step 2's catalogue verifier in `#1694`.
