# Germany (Schleswig-Holstein): LfU SH Pegel open data (`de_sh`) — series identity and physical meaning

Establish Step 3 of the `de_sh` provider port: verified `SourceIdentity` and
`PhysicalFacts` definitions across all four publisher `valueType` codes (`mw`,
`ew`, `thw`, `tlw`), slot-level `AnnotationSchema` definitions for
`abfluss_status` and `wasserstand_status`, a pure fail-closed CSV observation
parser, retained multi-office Step 3 witness recordings in
`RivRetrieve/verification-evidence`, and a rebuilt certified **Format v4**
`de_sh` catalogue on `port/de-sh` whose `source_series.parquet` and
`physical_facts.parquet` reflect the established Step 3 contracts.

Verified completion of the Step 3 work below completes
[#1775](https://github.com/RivRetrieve/RivRetrieve/issues/1775), Step 3 of
[Program #1301](https://github.com/RivRetrieve/RivRetrieve/issues/1301)
(tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870));
publishing this vision alone does not. Follow
[Step 3 of the provider-port guide](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning),
[Use a dedicated port branch](../../docs/maintenance/provider-ports.md#use-a-dedicated-port-branch),
[Keep provider ports out of the shared engine](../../docs/maintenance/provider-ports.md#keep-provider-ports-out-of-the-shared-engine),
[docs/maintenance/evidence.md](../../docs/maintenance/evidence.md), the
completed [Step 1 vision](2026-12-31-de-sh-source-scope-and-access.md)
([#1774](https://github.com/RivRetrieve/RivRetrieve/issues/1774)), and the
completed [Step 2 vision](2026-12-31-de-sh-station-catalogue-and-metadata.md)
([#1770](https://github.com/RivRetrieve/RivRetrieve/issues/1770)).

In `RivRetrieve/RivRetrieve`, target `port/de-sh` as the base branch for all
PRs in Steps 1–7 (**never `main`**) and keep all changes strictly outside
shared-engine code (`src/rivretrieve/_internal/providers/de_sh/` and `tests/`).
Keep `plugin.py` at `CatalogueOnly()` until Step 5 (`#1769`); request planning,
window/caching rules, and `PublisherServicePolicy` (`fetch.py`, `config.py`)
belong to Step 4 (`#1776`). In `RivRetrieve/verification-evidence`, follow that
repository's `main` branch and archive-intake conventions.

## Empirical baseline established before authoring

Cross-checks across retained Step 1 recordings (`de_sh-access-2026-12-31-v1`),
E-STREAMS (`114069` *Treia* and `114200` *Padenstedt*), and a bounded 9-file
multi-office probe across all four LKN.SH offices (`Kiel`, `Husum`, `Itzehoe`,
`Flintbek`) plus full-name coastal/estuarine gauges established the following
source facts:

1. **Exact CSV format and units across all 841 CKAN packages:**
   - All 221 `Abfluss` packages share one CKAN `notes` template and official
     Frictionless schema `https://opendata.schleswig-holstein.de/schema/pegel-abfluss.json`:
     `iso-8859-1`, `;`-delimited, header `Zeit;abfluss;abfluss_status;valueType`,
     `unit: "m3/s"`, `missingValues: ["null"]`, `abfluss_status` integer `0`
     (*nicht qualitätsgesichert*) / `1` (*qualitätsgesichert*), `valueType`
     enum `["ew", "mw", "thw", "tlw"]`.
   - All 620 `Wasserstand` packages share one CKAN `notes` template and
     official Frictionless schema
     `https://opendata.schleswig-holstein.de/schema/pegel-wasserstand.json`:
     `iso-8859-1`, `;`-delimited, header
     `Zeit[MEZ];wasserstand;wasserstand_status;valueType`, `unit: "cm"`,
     `missingValues: ["null"]`, `wasserstand_status` integer `0`/`1`,
     `valueType` enum `["ew", "mw", "thw", "tlw"]`.
2. **All four `valueType` codes occur in retained `de_sh` gauges — and `ew`
   + `mw` coexist inside the same CSV file:**
   - `mw` (*Mittelwert*): `100%` `00:00:00` daily timestamps across all 13
     probed CSVs (`86,400 s` daily cadence, with leading/interior/trailing
     `"null"` rows such as `1984-11-02 00:00:00;null;0;mw`). Independent
     E-STREAMS cross-check (`114069` `n = 13,668`, `13,666` within `1e-3 m³/s`,
     `mean_abs = 0.00026 m³/s`; `114200` `n = 13,493`, `13,395` within
     `1e-3 m³/s`, `mean_abs = 0.00041 m³/s`) confirms **`lag = 0`**
     (`YYYY-MM-DD 00:00:00` maps directly to calendar day `YYYY-MM-DD`).
   - `ew` (present in the official Frictionless schema enum, omitted from CKAN
     `notes` prose): irregular single/instantaneous readings appearing **mixed
     in the same `_w_messwerte.csv` file** ahead of the `mw` daily era — e.g.,
     `114488` *Poggensee* (`LKN, Flintbek`: `10,371` `ew` rows `1994–2016` at
     irregular times `01:00`, `02:00`, `12:00`, `14:00`, `11:30`, followed by
     `3,980` `mw` rows `2016–2026`, `0` overlapping non-null dates) and
     `114479` *Lankauer See* (`LKN, Flintbek`: `515` `ew` rows `1993–2016` +
     `3,931` `mw` rows `2016–2026`).
   - `thw` (*Tidehochwasser*) and `tlw` (*Tideniedrigwasser*): paired irregular
     semi-diurnal minute-level tidal extremes in retained estuarine gauges
     (`110022` *Kasenort* / *Stör*, `114546` *Stör*, `110046` *Neufeld-Hafen
     AP* / *Elbe*), with `0` `mw` rows.
3. **Fixed `MEZ` (`UTC+01:00`, no DST) empirically verified on `Zeit[MEZ]`:**
   `110022` (`6` rows) and `114546` (`3` rows, e.g. `2024-03-31 02:05:00`)
   record valid timestamps during the skipped `Europe/Berlin` spring-forward
   hour `02:00–02:59` on the last Sunday of March.
4. **Coexisting stage vertical references (proving `SOURCE_SILENT`):**
   Neither `pegel-wasserstand.json` nor CKAN `notes` declares whether
   `Wasserstand in cm` is referenced to `PNP` (`gauge_zero`) or sea level
   (`above_sea_level`), and real CSVs exhibit **both regimes** (`114200`
   `pnp = 10.51 m`, `W = 12..164 cm` above `PNP`; `114069` `pnp = -4.99 m`,
   `W = 686..752 cm` above `PNP`; vs. `114396` `pnp = 25.654 m`,
   `W = 2671..2717 cm` above sea level, and `114397`/`114055` `pnp = 0.0`,
   `W = 2558..2561 cm` / `2080..2106 cm` above sea level). Claiming
   `vertical_reference = "gauge_zero"` provider-wide would therefore be
   factually false.

## Response-discovered 1:N series identity (`series.py`)

Because CKAN metadata does not reveal which `valueType` stream(s) a gauge
publishes until its CSV is parsed — and a single CSV can hold multiple distinct
`valueType` streams — model `de_sh` as a **response-discovered 1:N provider**:

- **Offline catalogue placeholders (`source_series.parquet` and
  `products.parquet`):**
  - Keep the two catalogue products (`abfluss` and `wasserstand`) in
    `products.parquet` with `observed_property = "discharge"` / `"stage"`,
    canonical `unit = "m3/s"` / `"m"`, and `frequency`, `statistic`,
    `period_type`, `period_anchor = "unknown"` (so the offline catalogue never
    falsely promises `P1D`/`mean` on tidal-only or `ew`-bearing gauges).
  - Emit one product-level placeholder `SourceDescription` per product in
    `source_series.parquet` with `SourceIdentity(namespace=f"de_sh.{product_id}",
    published_id=None, origin="response", evidence=...)` and `variant=None`.
  - Populate the placeholder `PhysicalFacts` with established product-wide
    facts (`quantity`, `source_unit`, `normalized_unit`, and `time_zone =
    "+01:00"` on `wasserstand`; `time_zone = SOURCE_SILENT` on `abfluss`;
    `vertical_reference` and `vertical_datum` `SOURCE_SILENT` on `wasserstand`
    and default `NOT_ESTABLISHED` on `abfluss`), leaving `frequency`,
    `statistic`, and `temporal_support` `NOT_ESTABLISHED` offline so
    `admission()` is `"supported"` for offline discovery by `quantity`
    (optionally narrowed by `variant`), while concrete stream identity and
    statistic/frequency facts are established at parse time. Offline queries
    filtering on `frequency="P1D", statistic="mean"` match zero `de_sh` routes
    until response parsing establishes concrete `mw` `SourceSeries` (e.g., for
    post-fetch `rr.pick(result, frequency="P1D", statistic="mean")` or runtime
    `SeriesScope.matches` checks).
- **Concrete runtime series (response-discovered):**
  - Group parsed CSV rows strictly by `valueType` (`"mw"`, `"ew"`, `"thw"`,
    `"tlw"`) and emit one concrete `SourceSeries` per distinct `valueType`
    present in the CSV:
    - `SourceIdentity(namespace=f"de_sh.{product_id}", published_id=value_type,
      origin="response", evidence=...)`
    - `variant = value_type`
  - Reuse existing concrete series via `reuse_known_series` and skip offline
    placeholder entries when filtering `known_series` (requiring both
    `identity.origin == "response"` and `identity.published_id is not None`)
    per `provider-ports.md`.

## Admitted `PhysicalFacts` per `valueType` stream

Admit all four publisher `valueType` codes (`mw`, `ew`, `thw`, `tlw`) as
distinct, non-collapsing streams so every gauge retained in Step 2's
`514`-station catalogue is retrievable while runtime/post-fetch daily-mean
filters (`frequency="P1D", statistic="mean"`) match concrete `mw` series
exclusively:

- **Quantity & unit:**
  - `abfluss`: `quantity = "discharge"`, `source_unit = "m3/s"`,
    `normalized_unit = "m3/s"` (canonical target `m3/s`).
  - `wasserstand`: `quantity = "stage"`, `source_unit = "cm"`,
    `normalized_unit = "cm"` (shared engine converts to canonical target `m`).
- **Stream-specific frequency, statistic, and clipping axis:**
  - `mw`: `frequency = "P1D"`, `statistic = "mean"`,
    `temporal_support = SOURCE_SILENT`, `clipping_axis = CALENDAR_DATE`.
  - `ew`: `frequency = SOURCE_SILENT`, `statistic = SOURCE_SILENT`,
    `temporal_support = SOURCE_SILENT`, `clipping_axis = SOURCE_TIMESTAMP`
    (because official `pegel-*.json` lists only the `"ew"` enum code without
    prose definition and CKAN `notes` omits `"ew"`).
  - `thw`: `frequency = SOURCE_SILENT`, `statistic = "max"`,
    `temporal_support = SOURCE_SILENT`, `clipping_axis = SOURCE_TIMESTAMP`.
  - `tlw`: `frequency = SOURCE_SILENT`, `statistic = "min"`,
    `temporal_support = SOURCE_SILENT`, `clipping_axis = SOURCE_TIMESTAMP`.
- **Time zone, day definition, and vertical reference:**
  - `wasserstand`: `time_zone = "+01:00"` (`KNOWN`, strict `±HH:MM` offset
    required by `ZoneValue` and `TimeAxis.UTC`, backed by `Zeit[MEZ]` and
    March spring-forward `02:xx` witnesses); `vertical_reference =
    SOURCE_SILENT`, `vertical_datum = SOURCE_SILENT`.
  - `abfluss`: `time_zone = SOURCE_SILENT` (since `pegel-abfluss.json` and
    `_q_messwerte.csv` headers declare only `Zeit`; observation rows and
    annotations carry `"unknown"`), with `vertical_reference` and
    `vertical_datum` at default `NOT_ESTABLISHED`.
  - `day_definition`, `timestamp_anchor`, and `label_time` remain
    `SOURCE_SILENT` / `None` across both products (not published by LfU SH).
- Keep all `PhysicalFacts` `facts_id` values content-addressed via
  `stable_id(fact.model_dump_json(exclude={"facts_id"}))`.

## Pure CSV parser and fail-closed validation

Implement a pure, network-free CSV observation parser (usable directly in Step
3 unit/recorded tests and wired into the Step 4/5 fetcher later):

- **Decoding & header validation:** Decode strictly as `iso-8859-1`
  (`errors="strict"`), split semicolon-delimited rows, ignore blank trailing
  lines, and require the exact 4-column header:
  - `abfluss`: `Zeit;abfluss;abfluss_status;valueType`
  - `wasserstand`: `Zeit[MEZ];wasserstand;wasserstand_status;valueType`
- **Row parsing & missing-value handling:**
  - Parse `YYYY-MM-DD HH:MM:SS` timestamps strictly into naive `datetime`
    objects. For `mw` rows, require `00:00:00` time-of-day (fail closed if a
    `mw` row carries a non-midnight timestamp).
  - Treat exact `"null"` (matching official schema `missingValues: ["null"]`)
    as an unmeasured slot (`measured = False`, excluded from measured value
    rows, preserved in slot-level annotations); preserve finite numeric values
    including `0.0` verbatim (reject `NaN`/`inf` or unparseable numeric tokens).
  - Require `valueType` in `{"mw", "ew", "thw", "tlw"}` and status in `{"0",
    "1"}` (parsed as integer `0` / `1`).
  - Partition parsed slots by `valueType`, sort each stream chronologically by
    timestamp, emit deterministic stream ordering, and construct columnar
    Polars frames via `build_native_frame` / `build_rows_frame`.
- **Fail-closed error contract:** Raise `UnsupportedSourceStructureError`
  (never `OutcomeStatus.UNSUPPORTED`) on invalid encoding, empty/headerless
  payload, mismatched header, wrong column count, invalid timestamp or numeric
  token, non-`00:00:00` `mw` timestamp, unknown `valueType`, status outside
  `{0, 1}`, or duplicate `(timestamp, valueType)` pairs within a stream.
  Header-only or all-`"null"` valid CSVs are not structure errors: a
  header-only CSV returns zero streams cleanly, and an all-`"null"` stream
  with observed `valueType` rows emits its concrete `SourceSeries` alongside
  empty measured rows and its unmeasured slot-level `"null"` annotations so
  `(series_id, facts_id)` validation passes.

## Slot-level observation annotations (`annotations.py`)

Declare two product-specific `AnnotationSchema` objects preserving verbatim
publisher column names, verified plain-English descriptions, and official
Frictionless schema `reference_url` links:

1. `DE_SH_ABFLUSS_OBSERVATION_SCHEMA` (`schema_id = "de_sh.abfluss_observations"`,
   `scope = AnnotationScope.OBSERVATION`):
   - Field `abfluss_status` (`Int8`): verbatim LfU SH discharge quality flag
     (`0` = *nicht qualitätsgesichert*, `1` = *qualitätsgesichert*),
     `reference_url = "https://opendata.schleswig-holstein.de/schema/pegel-abfluss.json"`.
2. `DE_SH_WASSERSTAND_OBSERVATION_SCHEMA`
   (`schema_id = "de_sh.wasserstand_observations"`,
   `scope = AnnotationScope.OBSERVATION`):
   - Field `wasserstand_status` (`Int8`): verbatim LfU SH stage quality flag
     (`0` = *nicht qualitätsgesichert*, `1` = *qualitätsgesichert*),
     `reference_url = "https://opendata.schleswig-holstein.de/schema/pegel-wasserstand.json"`.

Construct per-stream annotation tables with
`ObservationAnnotationTable.from_slot_rows` (passing `time_zone="+01:00"` for
`wasserstand` and `time_zone="unknown"` for `abfluss`, matching observation
row `time_zone` values verbatim; when a multi-stream CSV emits multiple
`valueType` streams sharing one `schema_id`, keep stream-local
`measurement_indices` per stream and combine via `AnnotationBundle.merge_sorted`
when assembling a multi-stream `ParsedSeries` or bundle) so both measured rows
and `"null"` unmeasured slots retain their `0`/`1` status flag without
altering `ObservationResult.data`, creating status-based variants, or emitting
per-row quality-code issues.

## Private evidence, catalogue rebuild, and verification

Step 3 coordinates updates in `RivRetrieve/verification-evidence` (`main`) and
`RivRetrieve/RivRetrieve` (`port/de-sh`, **never `main`**):

1. **Private evidence archive (`RivRetrieve/verification-evidence`, `main`):**
   - Capture and publish a bounded Step 3 multi-office witness collection
     (e.g., `de_sh-series-2026-12-31-v1`, anonymous serial `>= 1.3 s` on
     `hsi-sh.de`, verified via `archive validate` and independent `archive
     fetch` SHA-256 parity; remove local staging directories immediately)
     retaining genuine `.body` + `.receipt.json` witnesses across all four LKN
     offices and all four `valueType` codes:
     - `114488` *Poggensee* (`LKN, Flintbek`, mixed `ew` + `mw`, `1,549`
       `"null"` slots) and `114479` *Lankauer See* (`LKN, Flintbek`, mixed
       `ew` + `mw`);
     - `114105` *Witzeeze* (`LKN, Kiel`, active Q + W, `de_niwis` overlap);
     - `114551` *Kasenort-Binnen* (`LKN, Itzehoe`, `Binnenpegel` daily `mw`);
     - `114535` *Efkebüll BP* (`LKN, Husum`, retired lake-outlet Q + W);
     - `110046` *Neufeld-Hafen AP* (`Elbe`, full-name LKN, `thw` + `tlw`).
   - Register the collection in `inventory/collections.json`, add any needed
     `archive/test_bindings.py` entries (including Step 1 `de-sh-schema-abfluss`
     and `de-sh-schema-wasserstand` bindings in `declarations/de_sh/catalogue.json`
     so Step 3 catalogue `PhysicalFacts` evidence facts trace directly to the
     official retained Frictionless schemas), and extend
     `research/de-sh-source-access.md` with Step 3 findings (all four
     `valueType` codes, mixed `ew`/`mw` files, fixed `MEZ` DST proof,
     E-STREAMS `lag = 0` check, coexisting `PNP` vs. sea-level stage regimes,
     and `AnnotationSchema` contract).
   - Pass `archive validate` and `pytest -q` in `verification-evidence`.
2. **Public `de_sh` Step 3 code, rebuilt catalogue, and tests
   (`RivRetrieve/RivRetrieve`, `port/de-sh`):**
   - Implement `series.py`, `annotations.py`, and pure CSV parsing in
     `src/rivretrieve/_internal/providers/de_sh/` (exact internal helper split
     left to implementation), wire `generate_catalogue.py` / `origins.py` /
     `catalogue_build.py` to emit the Step 3 response-origin `SourceDescriptions`
     (updating `_PROVENANCE_SPEC` / `carrier_transformation_name` for the bound
     Frictionless schemas and including Step 3 declarations in
     `CATALOGUE_BUILD_DECLARATIONS`), and rebuild the certified Format v4
     `catalogue/` artifacts against merged `verification-evidence` `main`.
   - Add focused synthetic unit tests (`tests/test_de_sh_series.py` covering
     all four `valueType` streams, mixed `ew`+`mw` separation, `"null"` slots
     + slot-level `status` annotations, `0.0` preservation, `iso-8859-1`
     decoding, fail-closed `UnsupportedSourceStructureError` guards, `time_zone`
     and `vertical_reference` contracts, and placeholder `known_series`
     filtering) plus `-m recorded` multi-office CSV tests gated via `verify.py`.
   - Confirm zero shared-engine file modifications and `plugin.py` still at
     `CatalogueOnly()`.
   - Pass `ruff check`, `ty check`, `docs/scripts/metadata_fields.py --check`,
     `pytest --logic-only` (all `de_sh`, catalogue, descriptor, pushdown, and
     packaging tests), controlled `verify.py --catalogue-inputs` (for the
     rebuilt catalogue, Frictionless schema provenance bindings, and
     `test_station_metadata_sources.py`), and controlled
     `verify.py --tests -- tests/test_de_sh_series.py` (to execute the
     `-m recorded` multi-office CSV tests against genuine retained witnesses)
     against merged `verification-evidence` `main` and merged `port/de-sh`,
     removing heavy ephemeral `verify.py` subdirectories immediately after
     inspecting logs/summaries.
3. **Public handoff:**
   - Post a concise, safe public Step 3 handoff summary on
     [#1775](https://github.com/RivRetrieve/RivRetrieve/issues/1775) (keeping
     private material out of public code/issues), mark `#1775` complete
     (closed) once both PRs are merged and verified, and keep `#870` at
     `- [ ] 🚧`.

Step 3 is complete when the Step 3 witness collection, updated declarations,
and extended `research/de-sh-source-access.md` are merged on
`RivRetrieve/verification-evidence` (`main`), `series.py`, `annotations.py`,
pure CSV parsing, rebuilt Format v4 catalogue artifacts, and tests are merged
on `port/de-sh` with passing controlled `verify.py --catalogue-inputs` and
`verify.py --tests -- tests/test_de_sh_series.py` certification, and the safe
handoff summary is posted on `#1775`. Stop at the Step 3 handoff; do not begin
Steps 4–7.
