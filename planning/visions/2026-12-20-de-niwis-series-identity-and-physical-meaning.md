# Germany (Nationwide): BfG/LAWA NIWIS (`de_niwis`) — series identity and physical meaning

Establish Step 3 of the `de_niwis` provider port: formal `SourceIdentity`,
`PhysicalFacts`, admission (`supported`), `-777.0` missing-value sentinel
masking, and observation-level `AnnotationSchema` (`flag`) for Germany's
BfG/LAWA NIWIS daily discharge (`abfluss`) and daily stage (`wasserstand`)
series, upgrading the packaged Format v4 `de_niwis` catalogue on
`port/de-niwis` from Step 2 placeholder descriptions (`unsupported`) to
certified Step 3 series descriptions (`supported`) while keeping
`CatalogueOnly()` until Steps 4–5.

Verified completion of the Step 3 work below completes
[#1439](https://github.com/RivRetrieve/RivRetrieve/issues/1439), Step 3 of
[Program #1375](https://github.com/RivRetrieve/RivRetrieve/issues/1375)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 3 of the provider-port guide](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning),
[docs/catalogue-provenance.md](../../docs/catalogue-provenance.md),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), the
completed [Step 1 vision](2026-12-20-de-niwis-source-scope-and-access.md)
([#1437](https://github.com/RivRetrieve/RivRetrieve/issues/1437)), and the
completed [Step 2 vision](2026-12-20-de-niwis-station-catalogue-and-metadata.md)
([#1438](https://github.com/RivRetrieve/RivRetrieve/issues/1438)).

In `RivRetrieve/RivRetrieve`, target `port/de-niwis` as the base branch for all
PRs in Steps 1–7 (**never `main`**). In `RivRetrieve/verification-evidence`,
follow that repository's `main` branch and archive-intake conventions.

## Verified empirical foundation and optional Step 3 witness check

Step 1 (`de_niwis-access-2026-12-20-v1`) and Step 2
(`de_niwis-catalogue-2026-12-20-v1`, `de_niwis-catalogue-native-2026-12-20-v1`)
in `RivRetrieve/verification-evidence` already retain complete documentary and
multi-jurisdiction observation evidence across all `395` surface-water stations
and `15` German jurisdictions (`WSV` + `14` Länder):

- **Retained CMS documentary witnesses:**
  - `/api/redaktion/215` (API docs): documents `/api/daten/abfluss` and
    `/api/daten/wasserstand` JSON arrays (`datum` in ISO `YYYY-MM-DD`, decimal
    point `messwert`, `einheit`, `flag`).
  - `/api/redaktion/203` (Glossar): explicitly defines NIWIS time series as
    daily means (*"In NIWIS werden Tagesmittelwerte verwendet. Diese werden aus
    kontinuierlichen oder diskreten Einzelmessungen berechnet..."*) and defines
    `Wasserstand` as distance above `Pegelnullpunkt` (*"Abstand zwischen
    Pegelnullpunkt (festgelegte Bezugshöhe) und der Wasseroberfläche"*).
  - `/api/redaktion/227` (FAQ): explicitly confirms daily means (*"täglich
    aktualisierten Messwerte (Tagesmittelwerte, ungeprüft oder geprüfte
    Daten)"*), mixed raw/provisional and validated records without a per-row
    validation status, and `-777` as the upstream missing-value sentinel.
- **Exhaustive audit of all `844` Step 2 observation bodies (`708,930` rows across `395` stations):**
  - Exact JSON key set on `708,930 / 708,930` rows:
    `("datum", "einheit", "flag", "messstelleNr", "messwert")`, zero extra
    keys, zero duplicate dates per station.
  - Exact `datum` format on `708,930 / 708,930` rows: plain `YYYY-MM-DD` (no
    time component or UTC offset).
  - Exact `einheit` uniformity: `386,610 / 386,610` `abfluss` rows carry
    `"m³/s"`; `322,320 / 322,320` `wasserstand` rows carry `"cm"`.
  - Exact `-777.0` / `flag` partition across all `708,930` rows:
    - `100%` of non-null `flag` rows (`188,527 / 188,527`: `BfGAdded`
      `110,940`, `Fehlwert` `77,272`, `BfGUnplausibel` `315`) carry
      `messwert == -777.0`.
    - `100%` of measured rows (`520,403 / 520,403`, including `24` genuine
      negative `wasserstand` values down to `-15.0 cm`) carry `flag == null`.
- **Optional Step 3 CMS check:**
  - During implementation, perform a bounded read-only check of
    `/api/redaktion/207` (*Anwendungshandbuch*) — and any other linked CMS
    methodology page discovered from NIWIS — solely to verify whether NIWIS
    publishes explicit definitions for `BfGAdded`, `BfGUnplausibel`,
    `Fehlwert`, or a daily time-zone / hydrological-day boundary.
  - If `/api/redaktion/207` (or another official page) adds new documentary
    facts, archive it in a small `de_niwis-series-meaning-2026-12-20-v1`
    collection and bind it in `declarations/de_niwis/catalogue.json`; if it
    adds no new series-meaning facts (matching Step 1 observations), reuse the
    already-retained `de-niwis-cms-faq-227`, `de-niwis-cat-cms-glossar-203`,
    `de-niwis-cms-api-docs-215`, and Step 2 observation recordings directly
    without unnecessary duplicate captures.

## Settled series identity, physical facts, and admission

### 1. Product IDs, `SourceIdentity`, and absence of stream `variant`s

- Keep Step 2's native REST route product IDs **`abfluss`** and
  **`wasserstand`** (no renaming churn; users discover via
  `rr.find(provider="de_niwis", quantity="discharge"|"stage", frequency="P1D", statistic="mean")`).
- Declare `SOURCE_NAMESPACE = "de_niwis.daten"` in
  `src/rivretrieve/_internal/providers/de_niwis/series.py`.
- Published series identity for `(station_id, product_id)`:
  - `namespace = "de_niwis.daten"`
  - `published_id = product_id` (`"abfluss"` or `"wasserstand"`, matching the
    NIWIS REST route `/api/daten/{product_id}` and enabling compact
    `SourceDescription` grouping in `source_series.parquet`, as in
    `de_pegelonline` and `de_rlp`)
  - `variant = None` — NIWIS publishes a single daily stream per
    `(station, product)` mixing historical validated and recent unvalidated
    (*"ungeprüft oder geprüfte"*) values with no per-row validation selector.

### 2. Admitted `PhysicalFacts` and unit conversions

| `product_id` | `quantity` | `source_unit` | `normalized_unit` | Conversion (`admission`) | `frequency` | `statistic` | `clipping_axis` | `vertical_reference` | `vertical_datum` |
|---|---|---|---|---|---|---|---|---|---|
| `abfluss` | `discharge` (`KNOWN`) | `m³/s` (`KNOWN`) | `m3/s` | `supported` → `m3/s` (`×1.0`, `+0.0`) | `P1D` (`KNOWN`) | `mean` (`KNOWN`) | `CALENDAR_DATE` | `NOT_ESTABLISHED` | `NOT_ESTABLISHED` |
| `wasserstand` | `stage` (`KNOWN`) | `cm` (`KNOWN`) | `cm` | `supported` → `m` (`×0.01`, `+0.0`) | `P1D` (`KNOWN`) | `mean` (`KNOWN`) | `CALENDAR_DATE` | `gauge_zero` (`KNOWN`) | Per-station verbatim `hoehensystem` (`KNOWN`, `16` distinct German datum labels across `395/395` stations) |

- **Explicit `SOURCE_SILENT` temporal facts (never inferred):**
  - `time_zone = EvidenceState.SOURCE_SILENT`
  - `day_definition = EvidenceState.SOURCE_SILENT`
  - `temporal_support = EvidenceState.SOURCE_SILENT`
  - `timestamp_anchor = EvidenceState.SOURCE_SILENT`
  - `label_time = None`
  - Attach verified `catalogue:de_niwis:...` evidence references (matching
    `provenance.json` fact names) to both `KNOWN` and `SOURCE_SILENT`
    `EvidenceFact` entries so auditability of checked documents is preserved.
  - Unless `/api/redaktion/207` explicitly declares a uniform nationwide time
    zone or hydrological day boundary across all 15 authorities (and is
    verified across jurisdictions), keep all four temporal fields
    `SOURCE_SILENT` and `label_time = None`.
- **Compact `SourceDescription` and `PhysicalFacts` grouping (`17` rows total):**
  - `abfluss`: `1` product-wide `SourceDescription` row (`station_id=None`,
    `station_ids=()`, `published_id="abfluss"`) referencing `1` `PhysicalFacts`
    row (`vertical_reference=NOT_ESTABLISHED`,
    `vertical_datum=NOT_ESTABLISHED`).
  - `wasserstand`: `16` `station_ids`-grouped `SourceDescription` rows
    (`station_id=None`, `station_ids=(...)`, `published_id="wasserstand"`),
    one per verbatim `hoehensystem` label covering all `395` stations and
    referencing `16` corresponding `PhysicalFacts` rows. Fail closed if any
    surface-water station has a missing or blank `hoehensystem` (`395/395` are
    non-null and non-blank in the retained corpus).
- **Response-unit verification helper (for Step 4/5 parsing):**
  - Validate that every `abfluss` observation row declares `einheit == "m³/s"`
    and every `wasserstand` observation row declares `einheit == "cm"`; raise
    `UnsupportedSourceStructureError` (mapping to `OutcomeStatus.FAILED` with
    issue code `source.unsupported_structure` in Steps 4–5) on unexpected
    units, malformed rows, booleans, or non-finite floats rather than silently
    scaling an unknown unit or conflating structural failures with
    `OutcomeStatus.UNSUPPORTED`.

### 3. `-777.0` sentinel masking and observation `AnnotationSchema`

- **Observation-level schema only (`src/rivretrieve/_internal/providers/de_niwis/annotations.py`):**
  - Declare `DE_NIWIS_OBSERVATION_SCHEMA` (`schema_id="de_niwis.daily_observations"`,
    `provider_id="de_niwis"`, `scope=AnnotationScope.OBSERVATION`) with one
    field:
    - `flag` (`dtype="String"`): verbatim NIWIS observation `flag` string
      preserved without ranking or reinterpretation. Observed values across all
      `395` stations are `Fehlwert` (upstream missing-value marker),
      `BfGAdded` (BfG-inserted missing-value slot), and `BfGUnplausibel`
      (BfG-flagged implausible/masked slot), plus `null` on measured rows; any
      unseen future flag string is preserved verbatim.
    - `reference_url`: `"https://niwis-online.de/api/redaktion/227"` (verified
      `HTTP 200` official NIWIS FAQ CMS endpoint retained in
      `de_niwis-access-2026-12-20-v1`, documenting `Tagesmittelwerte`, mixed
      raw/validated data, and `-777` missing-value handling).
  - Do **not** add a redundant series-level `AnnotationSchema`
    (`AnnotationScope.SERIES`): Format v4 station metadata already exposes
    `hoehePnp`, `hoehensystem`, `lizenz`, `landcode`, `institution`, and
    `betreiber`, and the mixed raw/validated regime applies uniformly across
    the provider.
- **Sentinel masking and unmeasured-slot contract (helper tested in Step 3, consumed by Step 4/5 `parse.py`):**
  - A row is **unmeasured** iff `messwert is None` or `float(messwert) == -777.0`
    (also fail closed via `UnsupportedSourceStructureError` on booleans or
    non-finite floats like `NaN`/`Inf`).
  - Genuine negative values distinct from `-777.0` (such as `-15.0 cm` stage
    below gauge zero) are **measured** canonical values and must never be
    masked.
  - Canonical `ObservationResult.data` emits **only measured rows** (never
    `-777.0` or `null`).
  - Observation annotations are built with
    `ObservationAnnotationTable.from_slot_rows(..., time_zone="unknown", ...)`
    (paired with `ZoneValue("unknown")` and direct `ParsedSeries` construction
    in Step 5 `parse.py`, since `parse_mapped_series` only supports
    `from_measured_rows`) so that:
    - unmeasured sentinel slots (`measured=False`, `measurement_indices=None`)
      retain their `datum` slot and exact `flag` (`Fehlwert`, `BfGAdded`,
      `BfGUnplausibel`, or `null` if an unflagged `-777.0` ever appears);
    - measured rows (`measured=True`, `measurement_indices=0..k-1`) preserve
      their `flag` (`null` in all `520,403` audited rows, or verbatim string if
      NIWIS ever attaches a non-null flag to a finite non-sentinel measurement).

## Planned code, catalogue, and evidence changes

### `RivRetrieve/verification-evidence` (`main`)
1. Optionally archive `de_niwis-series-meaning-2026-12-20-v1` **only** if a
   new CMS document (e.g., `/api/redaktion/207`) contributes additional
   series-meaning facts beyond Step 1/Step 2 retained recordings.
2. Update `declarations/de_niwis/catalogue.json`:
   - Add `de-niwis-cms-faq-227` (`access_web/de-niwis-cms-faq-227.body`,
     already retained in `de_niwis-access-2026-12-20-v1`) to `captures` and
     `publication_acquisitions` (plus `/207` if newly retained).
   - Bind `source.product.series_meaning_witnesses` (covering daily-mean
     `Tagesmittelwerte`, `Wasserstand` gauge-zero reference, `m³/s`/`cm`
     observation units, and `-777` sentinel / `flag` semantics).
   - Advance `"status"` to `"step3_series_identity_and_physical_meaning"`.
3. Extend `verification/de_niwis/catalogue.py`:
   - Independently verify retained Glossar (`/203`) `Tagesmittelwerte` +
     `Pegelnullpunkt` excerpts, FAQ (`/227`) `Tagesmittelwerte` + `-777`
     excerpts, and exhaustive Step 2 observation-body invariants (exact key
     set, `YYYY-MM-DD` date format, `0` duplicate dates, `einheit` uniformity
     `"m³/s"` / `"cm"`, `-777.0` / `flag` co-occurrence, and verbatim
     `hoehensystem` per station).
4. Extend `tests/source/test_de_niwis_catalogue.py` and
   `tests/test_de_niwis_catalogue_evidence.py` to certify Step 3 `series.py`,
   `annotations.py`, `products.parquet` (`frequency="P1D"`, `statistic="mean"`),
   `physical_facts` / `admission="supported"`, all `16` `hoehensystem` stage
   vertical-datum groupings, `SOURCE_SILENT` temporal fields, and
   `DE_NIWIS_OBSERVATION_SCHEMA`.
5. Append the Step 3 section to `research/de-niwis-source-access.md`.

### `RivRetrieve/RivRetrieve` (`port/de-niwis`, never `main`)
1. Add `src/rivretrieve/_internal/providers/de_niwis/annotations.py` defining
   `DE_NIWIS_OBSERVATION_SCHEMA` (`flag: String`, `reference_url="https://niwis-online.de/api/redaktion/227"`)
   and a helper to build `ObservationAnnotationTable` via
   `from_slot_rows(..., time_zone="unknown", ...)` with `-777.0` masking.
2. Add `src/rivretrieve/_internal/providers/de_niwis/series.py` defining
   `SOURCE_NAMESPACE`, `PRODUCT_SPECS`, `physical_facts()`,
   `catalogue_product_rows()`, `describe_associations()`, and strict
   row/unit/sentinel classification helpers (`UnsupportedSourceStructureError`
   on malformed rows, unexpected `einheit`, booleans, or non-finite values).
   Keep `series.py` and `annotations.py` free of `catalogues.{schemas,native,publication}`
   and `catalogue_origins` imports per `tests/test_provider_architecture_contracts.py`.
3. Update `src/rivretrieve/_internal/providers/de_niwis/origins.py` and
   `generate_catalogue.py`:
   - Bind `source.product.series_meaning_witnesses` into `product` carrier
     facts and `CATALOGUE_BUILD_DECLARATIONS` (referencing `series.py` and
     `annotations.py`, keeping `tests/test_de_niwis_catalogue.py`'s
     `build_inputs` fixture aligned).
   - Extend `_read_selection_and_originals()`'s capture-kind allowlist in
     `generate_catalogue.py` to admit `"faq"` (and `"handbuch"` if `/207` is
     added).
   - Replace Step 2 `generic_source_descriptions(base_artifact, None)` with
     `describe_associations(native_table, base_artifact)` and project
     `products.parquet` via `catalogue_product_rows()`.
   - Keep `declaration.py` as `CatalogueOnly()` (live acquisition comes in
     Steps 4–5).
4. Rebuild and commit the certified Format v4
   `src/rivretrieve/_internal/providers/de_niwis/catalogue/` artifacts against
   the merged `RivRetrieve/verification-evidence` `main` SHA via controlled
   `verify.py --catalogue-inputs`.
5. Expand `tests/test_de_niwis_catalogue.py` and add
   `tests/test_de_niwis_series.py` covering:
   - `rr.find(provider="de_niwis", quantity="discharge"|"stage", frequency="P1D", statistic="mean")`
     returning `admission == "supported"` for all `395` stations;
   - all `16` verbatim `hoehensystem` vertical datums on `wasserstand` and
     `NOT_ESTABLISHED` on `abfluss`;
   - explicit `SOURCE_SILENT` temporal fields and `label_time is None`;
   - `-777.0` sentinel masking vs genuine negative stage (`-15.0 cm`),
     `ObservationAnnotationTable.from_slot_rows` preserving `Fehlwert` /
     `BfGAdded` / `BfGUnplausibel` on unmeasured slots and preserving any
     future non-null `flag` on measured rows, and failing closed with
     `UnsupportedSourceStructureError` on unexpected `einheit` or non-finite
     values;
   - update any shared reference/contract tests (`docs/_generated/reference-tables.md`
     if product metadata changes; check `scripts/generate_reference.py --check`
     and `docs/scripts/metadata_fields.py --check`).

## Verification and acceptance criteria

1. `RivRetrieve/verification-evidence`:
   - `python -B -m archive validate --catalogue inventory/collections.json`
     passes.
   - `pytest -q --ignore=tests/test_si_arso_catalogue_evidence.py` passes.
   - Merged to `verification-evidence` `main` before final catalogue stamping.
2. `RivRetrieve/RivRetrieve` (`port/de-niwis`):
   - Controlled `verify.py --catalogue-inputs` against the permanent merged
     `verification-evidence` `main` SHA and reviewed public SHA passes across
     both `tests/source/test_de_niwis_catalogue.py` and all public `de_niwis`
     certification tests (`test_catalogue_origin_certification.py`,
     `test_station_metadata_areas.py`, `test_catalogue_descriptor.py`,
     `test_catalogue_evidence.py`).
   - Public unit, discovery, packaging, lint (`ruff`), type (`ty`), and doc
     drift checks (`generate_reference.py --check`,
     `metadata_fields.py --check`) pass.
   - Independent reviews (`Gemini Hydrogen (High)`) approve both PRs before
     merge.
3. Reconcile `#1439` (post public-safe handoff summary and close as
   `completed`), update `#870` progress note while keeping `- [ ] 🚧` unticked,
   and hand off to Step 4 (`#1440`, `grill-me 1440`).
