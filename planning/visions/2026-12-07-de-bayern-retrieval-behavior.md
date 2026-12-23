# Germany (Bavaria) LfU GKD Bayern (`de_bayern`): Retrieval Behavior

## Context and Issue Association

- **Associated Effort:** [RivRetrieve/RivRetrieve#1222](https://github.com/RivRetrieve/RivRetrieve/issues/1222) — *Germany (Bavaria) port: 4. Retrieval behavior* (part of Program [RivRetrieve/RivRetrieve#876](https://github.com/RivRetrieve/RivRetrieve/issues/876), tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)).
- **Completion boundary:** Implementing and verifying this vision completes Effort **#1222**. It does **not** complete Program **#876** or Step 5 (**#1223**, *Provider integration*).
- **Target branch:** `port/de-bayern` (**never `main`**). All `RivRetrieve/RivRetrieve` pull requests for Steps 1–7 target `port/de-bayern` and are merged with `--merge` (never `--squash`) so pinned provenance commits remain reachable.
- **Prior completed Steps on `port/de-bayern`:**
  - Step 1 (#1219): `planning/visions/2026-12-04-de-bayern-source-scope-and-access.md` — `dl == "2"` CC BY 4.0 river scope, `robots.txt` boundaries, anonymous stateless HTTPS `GET`, conservative `1.0 s` serial pacing.
  - Step 2 (#1220): `planning/visions/2026-12-05-de-bayern-station-catalogue-and-metadata.md` — `593` admitted river gauges, `crs = "unknown"`, descriptive `station_metadata.parquet`, derived `native.parquet` (`de_bayern-catalogue-native-2026-12-05-v1`).
  - Step 3 (#1221): `planning/visions/2026-12-06-de-bayern-series-identity-and-physical-meaning.md` — 12-product `SourceIdentity` and `PhysicalFacts` (`series.py`), `SERIES`-scope `de_bayern.series` schema (`annotations.py`), station-scoped `SourceDescriptions` (`4,940` `available` pairs across `24` groups, including per-station stage `vertical_datum` across `550` stage-available gauges).
- **Continuing private research record:** `research/de-bayern-source-access.md` in `RivRetrieve/verification-evidence` (currently pinned at `966a4de17a25f33464a2ca34acb52afb5f16e8c5` after Step 3).

---

## Objective

Establish, verify against genuine GKD Bayern responses, and implement the retrieval-behavior contract for all 12 admitted `de_bayern` river products (`discharge`, `stage`, `temperature` × `daily_mean`, `daily_max`, `daily_min`, `subdaily`) across the `593` CC BY 4.0 river gauges:

1. **Collect and retain targeted Step 4 retrieval-behavior evidence** in `RivRetrieve/verification-evidence` covering currently uncaptured GKD Bayern HTTP behaviors (empty windows, multi-year daily range behavior and `--` unmeasured cells, sub-daily summer `+1 h` boundary recovery and 31-day chunking, historical sub-daily reach, and malformed query parameter responses), and record the verified findings in Section 8 of `research/de-bayern-source-access.md`.
2. **Package per-station runtime routing and series-annotation metadata (`station_codes.json`)** inside `src/rivretrieve/_internal/providers/de_bayern/catalogue/`, checksum-verified against `croissant.json`, and republish the certified format-v3 packaged catalogue artifacts on `port/de-bayern`.
3. **Implement the `de_bayern` live retrieval stage modules** (`config.py`, `fetch.py`, `parse.py`) conforming to RivRetrieve's `SourceRequestPlanner` and `SharedParseProvider` (`parse_group`) contracts, with comprehensive unit and genuine retained-witness replay tests.

Keeping `declaration.py` registered as `CatalogueOnly` through Step 4 keeps retrieval-behavior verification cleanly decoupled from Step 5's `LiveStages` public API integration (#1223).

---

## Settled Decisions

### 1. Per-Station Runtime Routing and `de_bayern.series` Metadata (`station_codes.json`)

GKD Bayern observation URLs require exact per-`(station_id, theme)` route slugs (`{region}/{slug}-{station_id}`), which diverge across themes on 15 stations (for example `10091008` uses `passau/passau-10091008` for `wasserstand` vs. `passau/passau-donau-10091008` for `wassertemperatur`) and trigger `HTTP 406` on an unrecognized region segment. In addition, the Step 3 `de_bayern.series` schema requires `(is_virtual_gauge, operator)`. Neither per-theme slugs nor `(is_virtual_gauge, operator)` are in `stations.parquet` or `station_metadata.parquet` (they live in `native.parquet`, which `pyproject.toml` excludes from wheels and sdists).

- **Decision:** Publish a deterministic, checksum-verified `station_codes.json` sidecar in `src/rivretrieve/_internal/providers/de_bayern/catalogue/` generated offline from `native.parquet` by `generate_catalogue.py`, matching the established `it_arpae` and `ee_est` pattern.
- **Contents per admitted `station_id` (`593` stations):**
  - Eligible per-theme route slugs (`abfluss`, `wasserstand`, `wassertemperatur` as `{region}/{slug}-{station_id}` when eligible, omitted or `null` when ineligible — preserving the Step 1/2 `dl == "2"` CC BY 4.0 boundary and `v == "W"` stage guard).
  - `is_virtual_gauge` (`bool`) and `operator` (`str | null`) for `de_bayern.series` annotation emission.
- **Integrity and runtime enforcement:**
  - Record `station_codes.json`'s SHA-256 digest in `croissant.json` (already natively supported by `src/rivretrieve/_internal/catalogues/descriptor.py:190-191`) and verify the digest + structural schema strictly when loading.
  - Planning-time validation and partial-batch isolation (zero out-of-scope HTTP calls):
    - Raise `FatalContractError` for malformed `station_id` (not 8 ASCII digits) or unconfigured `product_id` (absent from `config.products`).
    - For syntactically valid 8-digit `station_id` values absent from `station_codes.json`, or admitted stations whose requested theme has no eligible route slug (`slug is None`, such as `24569000` on stage or WT-only gauges on discharge/stage), do **not** issue an HTTP request and do **not** abort sibling valid pairs in the same batch; emit a per-pair metadata-settled `ObservationPlan` outcome with `OutcomeStatus.UNRESOLVED`, `InventorySnapshot(completeness=InventoryCompleteness.INCOMPLETE, origin="catalogue", ...)`, and a warning `Issue` (matching `de_bayern`'s `availability="unknown"` boundary without claiming proved non-existence on GKD).
  - Update `generate_catalogue.py` and `origins.py` (`CATALOGUE_BUILD_DECLARATIONS`) as needed, add `"de_bayern"` to the `station_codes.json` allowlists in `tests/test_catalogue_descriptor.py` and `tests/test_catalogue_origin_certification.py`, and republish all 17 certified format-v3 catalogue artifacts pinned to permanent merged `RivRetrieve/verification-evidence` `main`.

### 2. Missing `--` Cells and Negative Stage Values

GKD Bayern HTML tables explicitly render literal `--` cells for unmeasured slots (for example `['01.11.1966', '4,41', '--', '--']` on `11944004` daily discharge where daily `Mittelwert` is populated while `Maximum` and `Minimum` are `--`, or `['17.11.2026 21:30 Uhr', '--']` on sub-daily water temperature) and genuine negative stage values below local *Pegelnullpunkt* (for example `-34`, `-53` cm on `10039802`).

- **Decision (`--` unmeasured cells):** Emit explicit rows with `value=None` (`Float64` null), preserving GKD Bayern's published unmeasured slot (`value_state="published_null"` in the store) rather than dropping `--` rows or coercing them to `0.0`.
- **Outcome distinction:** Under shared-engine semantics (`driver.py`, `source_series.py`), a response containing dated rows whose values in a requested column are all `--` (such as an early historical `Maximum`/`Minimum` year) produces `OutcomeStatus.SUCCESS` with all-null `value` rows, whereas a valid empty table with zero data rows produces `OutcomeStatus.EMPTY`.
- **Decision (negative stage):** `parse.py` emits native `cm` values (`source_unit="cm"`, `ProductConfig.unit=Unit.CM`) verbatim including negative values; the shared engine (`admission()` / `conversion.py`) applies `* 0.01` (`cm -> m`) without any `< 0` filtering.
- **Number formatting:** Parse German decimal commas (`,`) and optional thousands dots (`.`) into finite `float` values; fail cleanly (`source.unsupported_structure`) on unexpected non-numeric tokens rather than silently coercing or dropping rows.

### 3. Request Windowing, Co-Acquisition, and Sub-Daily Summer `+1 h` Per-Chunk Start Lookback

Both observation routes accept inclusive German date query parameters `?beginn=DD.MM.YYYY&ende=DD.MM.YYYY` (since `WindowRenderingVocabulary.DATE_DMY` uses `/` rather than `.`, `plan_observations()` converts rendered `YEAR` or ISO `YYYY-MM-DD` strings to `DD.MM.YYYY` without shifting planner bounds, and always assigns `PlannedObservationRequest.fetch_window = rendered.bounds`).

- **Daily products (9 products — `.../jahreswerte/tabelle`):**
  - Default window declaration: `WindowGranularity("n-year-chunk")` with `size=5`, `WindowRenderingVocabulary.YEAR`, `StopConvention.INCLUSIVE`, and `fetch_padding=timedelta(0)` (so Jan 1 / Dec 31 queries do not spill into adjacent calendar years). `plan_observations()` formats `01.01.{rendered.start}` and `31.12.{rendered.stop}` and keeps `rendered.bounds` (`Jan 1 00:00:00 .. Dec 31 23:59:59.999999`).
  - **Verification guard:** If the Step 4 multi-year live probe uncovers any server row cap, truncation, or excessive response latency/size on 5-year daily queries, fall back to a smaller verified chunk size (such as `WindowGranularity("year")` with `fetch_padding=timedelta(0)`), recording the empirical evidence in `research/de-bayern-source-access.md`.
  - **Shared co-acquisition:** Group all requested daily statistics (`*_daily_mean`, `*_daily_max`, `*_daily_min`) sharing `(station_id, theme, rendered_window)` into **one** `PlannedObservationRequest` so one HTTP `GET` serves all three columns via `SharedParseProvider` (`parse_group`). Isolate per-column parse failures cleanly where appropriate while validating the full 4-column header contract.
- **Sub-daily products (3 products — `.../messwerte/tabelle`) and narrow shared-engine `start_extension`:**
  - **Why outer `fetch_padding` alone is insufficient:** GKD Bayern stores sub-daily observations in `MEZ` (`UTC+01:00`) and renders summer (`MESZ`) HTML tables shifted by `+1 h` (`beginn 01:00` through `(ende + 1 day) 00:45`). In `driver.py:2800-2802`, `fetch_padding` pads only the **outer** `FetchWindow` before `plan_windows()` splits it into disjoint `capped-span` chunks, and `driver.py:3507-3508` trims each chunk strictly to its own `RenderedWindow.bounds`. Without a **per-chunk** 1-day start lookback, every internal summer chunk seam silently drops `00:00..00:45` (4 readings), and shifting `beginn` inside provider code is disallowed by `docs/maintenance/provider-ports.md:256-257`.
  - **Shared-engine extension (mirroring `ar_ina`'s `stop_extension` in `engine.py:186-190,204` and `window_planning.py:217`):** Add an optional positive whole-day `start_extension: timedelta | None = None` field to `WindowDeclaration` for inclusive `DATE` `capped-span` windows (`src/rivretrieve/_internal/engine.py`, `src/rivretrieve/_internal/window_planning.py`, and `tests/test_internal_window_planning.py`). Each chunk's rendered `start` extends backward by `start_extension` (`cursor - start_extension`) while `RenderedWindow.bounds` remains the unextended disjoint ownership partition `[cursor 00:00:00, stop 23:59:59.999999]`.
  - **Sub-daily declaration:** `WindowGranularity("capped-span")`, `WindowRenderingVocabulary.DATE`, `StopConvention.INCLUSIVE`, `size=31` (`31`-day ownership chunks, policy-cappable via `request_window_days`), `start_extension=timedelta(days=1)`, `fetch_padding=timedelta(0)`. `plan_observations()` formats `beginn`/`ende` directly from `rendered.start`/`rendered.stop` (`YYYY-MM-DD` -> `DD.MM.YYYY`, requesting 32 calendar days on the wire for a 31-day chunk, e.g. `beginn=30.04.2024&ende=31.05.2024` with `bounds=[2024-05-01, 2024-05-31 23:59:59.999999]`). Every chunk recovers its leading `00:00..00:45` hour in summer, and `driver.py:3507-3508` trims each chunk to its disjoint `bounds` with zero lost boundary readings and zero cross-chunk duplicates.
  - **Verification guard:** Confirm in the Step 4 live probe that a 32-calendar-day (`30.04.2024–31.05.2024`) `messwerte/tabelle` request returns all rows without truncation and recovers `01.05.2024 00:00..00:45`, and that `/messwerte/tabelle` serves historical archive windows (not a short rolling retention window). If a smaller server cap is discovered, reduce `size` accordingly with retained evidence.

### 4. Sub-Daily DST Transition Sundays (`co_ideam` Precedent)

Step 3 verified uniformly across 8 Bavarian regions and all 3 quantities (`Q`, `W`, `WT`) that GKD Bayern's HTML renderer drops 4 readings (`92` rows instead of `96` at 15-min cadence; `23` instead of `24` at 1-hour cadence) on both European DST transition Sundays (`01:45 -> 04:00` 2-hour jump in spring; single un-disambiguated `02:00..02:45` in autumn).

- **Decision (following `co_ideam`):**
  - Emit the verbatim published rows with `time_zone="unknown"` on `TimeAxis.NATIVE`, preserving source row order and timestamp multiplicity (never accumulating sub-daily rows in a `dict[datetime, float]` that would collapse repeated timestamps).
  - Return normal `OutcomeStatus.SUCCESS` (`coverage="interval"`) with **no synthetic DST warning `Issue`** (consistent with `co_ideam`, `ar_ina`, `pe_senamhi`, and every existing RivRetrieve parser).
  - Keep the upstream twice-yearly 4-row HTML DST collision documented clearly in `docs/providers/de_bayern.md` (established in Step 3 and expanded in Step 7).

### 5. Step 4 (`#1222`) vs. Step 5 (`#1223`) Scope Boundary

- **In scope for Step 4 (`#1222`):**
  1. Bounded Step 4 live HTTP probes using RivRetrieve's policy-bound `1.0 s` serial transport (`max_in_flight=1`), published as an immutable supplemental collection in `RivRetrieve/verification-evidence` (for example `de_bayern-retrieval-behavior-2026-12-07-v1`), registered in `inventory/collections.json`, `archive/test_bindings.py`, declarations/tests, and Section 8 of `research/de-bayern-source-access.md`, merged onto `verification-evidence` `main` first.
  2. Narrow shared-engine `start_extension` support on `WindowDeclaration` (`src/rivretrieve/_internal/engine.py`, `src/rivretrieve/_internal/window_planning.py`, and `tests/test_internal_window_planning.py`) for inclusive `DATE` `capped-span` windows, mirroring `stop_extension`.
  3. `station_codes.json` emission in `generate_catalogue.py` / `origins.py` and certified packaged catalogue regeneration pinned to merged `verification-evidence` `main`.
  4. Provider stage modules:
     - `src/rivretrieve/_internal/providers/de_bayern/config.py` (`ProviderConfig` with `ZoneValue("unknown")`, 12 `ProductConfig` entries, `ProductWindowDeclarations`, route coordinate dataclasses, and verified `station_codes.json` loader helper).
     - `src/rivretrieve/_internal/providers/de_bayern/fetch.py` (`DeBayernRequestPlanner` implementing `SourceRequestPlanner`, co-acquiring shared daily tables, formatting `DD.MM.YYYY` query params directly from rendered windows without shifting planner bounds, emitting per-pair `OutcomeStatus.UNRESOLVED` for valid but uncatalogued/theme-ineligible pairs while raising `FatalContractError` on malformed `station_id` or unknown `product_id`, and wiring `parse_group` for multi-product daily fetches).
     - `src/rivretrieve/_internal/providers/de_bayern/parse.py` (stdlib `html.parser.HTMLParser(convert_charrefs=True)`, `parse` and `parse_group`, strict `<table class="tblsort">` header validation including WT's `Wassertemperatur [°C]` daily-mean column name vs. `Mittelwert [...]` on Q/W, German numeric + `--` null + native `cm` negative stage parsing, chronological ordering + duplicate-timestamp preservation, reuse of `known_series` for station-level stage `vertical_datum`, `de_bayern.series` `AnnotationBundle` attachment, and explicit `OutcomeStatus.EMPTY` vs. `OutcomeStatus.FAILED` + `Issue(code="source.unsupported_structure")` classification).
  5. Offline unit tests and genuine retained-witness replay tests (`tests/test_de_bayern_retrieval.py`, plus updates to `tests/test_de_bayern_catalogue.py`, `tests/test_catalogue_descriptor.py`, `tests/test_catalogue_origin_certification.py`, and private archive tests).
  6. Keep `src/rivretrieve/_internal/providers/de_bayern/declaration.py` registered as **`CatalogueOnly`**.
- **Explicitly deferred / out of scope for Step 4:**
  - Switching `declaration.py` to `LiveStages(stages_loader=...)` and adding live `observations` `PublisherServicePolicy` (Step 5, #1223).
  - Public `rr.get()` / `rr.series()` / store end-to-end integration tests and CAMELS-DE comparison (Steps 5–6, #1223–#1224).
  - Full user-guide documentation rewrite (Step 7, #1225) and alignment/final manual-review merge to `main` (Step 8, #1226).
  - Any other shared-engine changes beyond the narrow `WindowDeclaration.start_extension` extension above (if a Step 4 probe exposes another genuine shared-engine blocker, surface it explicitly rather than hiding a workaround in provider code).

---

## Targeted Step 4 Live Evidence Probes

Before locking parser empty-state predicates and chunk sizes, run one small, bounded, read-only capture batch (`1.0 s` serial pacing via RivRetrieve's policy-bound transport; zero `robots.txt`-disallowed paths) and archive every response + receipt as an immutable supplemental collection in `RivRetrieve/verification-evidence`:

1. **Empty windows (pre-record and future dates):**
   - `jahreswerte/tabelle` on `11944004` (`abfluss`) for a pre-record year (for example `01.01.1850–31.12.1850`) and a future year (for example `01.01.2030–31.12.2030`).
   - `messwerte/tabelle` on `11944004` (`abfluss`) for a pre-record window (for example `01.01.1850–02.01.1850`) and a future window (for example `01.01.2030–02.01.2030`).
   - *Verifies:* Exact HTTP status (`200` vs. non-`200`) and exact HTML empty-table / no-data markup so `parse.py` distinguishes affirmative `OutcomeStatus.EMPTY` from malformed/error `OutcomeStatus.FAILED`.
2. **Multi-year daily chunk and early-history `--` nulls:**
   - `jahreswerte/tabelle` on `11944004` (`abfluss`) for a 5-year span (`01.01.2020–31.12.2024`, expected `1,827` rows including leap years `2020` and `2024`) to verify zero row cap and measure response size.
   - `jahreswerte/tabelle` on `11944004` (`abfluss`) for `01.01.1966–31.12.1966` (or `11402001` `1901`) to retain a genuine `--` witness where `Mittelwert` is populated while `Maximum`/`Minimum` are `--`.
3. **Sub-daily summer start lookback, 32-day wire span, and historical archive reach:**
   - `messwerte/tabelle` on `11944004` (`abfluss`) for unpadded `01.05.2024–31.05.2024` vs. 1-day start-extended `30.04.2024–31.05.2024` (32 calendar days on the wire) to verify both no truncation and exact recovery of `01.05.2024 00:00..00:45`.
   - `messwerte/tabelle` on a long-running gauge (for example `11402001` *Kempten* `01.01.1980–02.01.1980` or `11944004` `01.01.2005–02.01.2005`) to confirm `/messwerte/tabelle` serves historical archive queries rather than a rolling window.
4. **Malformed query parameter / error page behavior:**
   - Reversed dates (`beginn=31.12.2024&ende=01.01.2024`) and an invalid date string (`beginn=99.99.2024&ende=31.12.2024`) on `11944004` `jahreswerte/tabelle`, complementing Step 1's retained `HTTP 404` (unknown station under valid region) and `HTTP 406` (unrecognized region segment) witnesses.

---

## Key Repository Facts and Constraints

- **Allowed vs. forbidden GKD Bayern routes (`robots.txt`):**
  - Allowed: `/de/fluesse/{abfluss,wasserstand,wassertemperatur}/{region}/{slug}-{id}/{jahreswerte,messwerte}/tabelle?beginn=DD.MM.YYYY&ende=DD.MM.YYYY`.
  - Strictly forbidden: `/webservices/`, `/de/downloadcenter/enqueue_download`, `/en/downloadcenter/enqueue_download`, `/de/downloadcenter/download`, `/en/downloadcenter/download`.
- **HTML table structure (verified in Steps 1 and 3):**
  - UTF-8 HTML `<table class="tblsort">`, rows rendered **newest-first** (parser must sort or reverse cleanly to chronological order while preserving duplicate timestamp order/multiplicity).
  - Daily headers:
    - `abfluss`: `['Datum', 'Mittelwert [m³/s]', 'Maximum [m³/s]', 'Minimum [m³/s]']` (`DD.MM.YYYY` dates).
    - `wasserstand`: `['Datum', 'Mittelwert [cm]', 'Maximum [cm]', 'Minimum [cm]']` (`DD.MM.YYYY` dates).
    - `wassertemperatur`: `['Datum', 'Wassertemperatur [°C]', 'Maximum [°C]', 'Minimum [°C]']` (`DD.MM.YYYY` dates — column 2 is named `Wassertemperatur [°C]`, not `Mittelwert [°C]`).
  - Sub-daily headers:
    - `abfluss`: `['Datum', 'Abfluss [m³/s]']` (`DD.MM.YYYY HH:MM Uhr` timestamps).
    - `wasserstand`: `['Datum', 'Wasserstand [cm]']` (`DD.MM.YYYY HH:MM Uhr` timestamps).
    - `wassertemperatur`: `['Datum', 'Wassertemperatur [°C]']` (`DD.MM.YYYY HH:MM Uhr` timestamps).
  - Zero `Prüfstatus` column on any HTML table; no observation-level annotation schema.
- **Shared-engine integration contracts:**
  - `RowsSchema` columns: `station_id`, `product_id`, `time` (`Datetime("us")`), `value` (`Float64`, nullable), `time_zone` (`"unknown"`), `series_id`, `facts_id`, `source_unit`.
  - Reuse `known_series` passed on `ConsumerNeed`/`Payload` (falling back to `series.source_series(...)`) so per-station stage `vertical_datum` (`430` `m NHN (DHHN2016)`, `110` `m NN (DHHN12)`, `9` `m NN (Alt_System)`, `1` `SOURCE_SILENT` on `24118355`) and `facts_id` match packaged `source_series.parquet` identically.
  - Attach `de_bayern.series` via `AnnotationBundle(series_tables={DE_BAYERN_SERIES_SCHEMA.schema_id: build_series_annotations(...)})` on `ParsedSeries.annotations`.
  - Daily `ProductConfig.semantics`: `Daily(DayDefinition("unknown"), DailyLabelTime("00:00"))` with `00:00:00` timestamps matching `ClippingAxis.CALENDAR_DATE`; sub-daily `ProductConfig.semantics`: `UnknownTemporalSupport()` matching `ClippingAxis.SOURCE_TIMESTAMP`.
  - HTML parsing must use stdlib `html.parser.HTMLParser(convert_charrefs=True)` (no `lxml`/`beautifulsoup4` dependencies); direct `httpx`/`requests`/`urllib` imports inside provider modules are banned by Ruff `TID251`.
  - `src/rivretrieve/_internal/catalogues/descriptor.py:190-191` already recognizes `station_codes.json`; `pyproject.toml` already packages `catalogue/*.json` (excluding only `catalogue/native.parquet`). Only test allowlists in `tests/test_catalogue_descriptor.py` and `tests/test_catalogue_origin_certification.py` need `"de_bayern"` added alongside `"ee_est"` and `"it_arpae"`.
  - Preserve `native.parquet` `retrieved_at` scoping in `generate_catalogue.py` (`map_*`, `wt_download`, `stammdaten` only) so adding Step 4 retrieval witnesses does not perturb `de_bayern-catalogue-native-2026-12-05-v1`.
  - Keep `research/de-bayern-source-access.md` free of em-dashes (`—`) and spaced double-hyphens (` -- `).

---

## Observable Evidence of Success

1. **Private evidence archive (`RivRetrieve/verification-evidence` merged onto `main` first):**
   - Supplemental collection (for example `de_bayern-retrieval-behavior-2026-12-07-v1`) published and validated via `python -m archive validate --catalogue inventory/collections.json`, with all receipts confirming `0` `robots.txt`-disallowed URLs.
   - Section 8 of `research/de-bayern-source-access.md` records dated Step 4 probe findings (empty-state HTML markers, multi-year daily completeness/size, summer `+1 h` start-lookback recovery, historical sub-daily reach, malformed-date error behavior) and updated declarations/bindings/tests pass cleanly.
2. **Packaged catalogue with `station_codes.json` (`port/de-bayern`):**
   - `station_codes.json` emitted deterministically for all `593` admitted stations, checksum-verified in `croissant.json`, and validated by controlled `verify.py --catalogue-inputs` on PR head against permanent merged `verification-evidence` `main` (status `"passed"`, zero failures).
   - `tests/test_catalogue_descriptor.py` and `tests/test_catalogue_origin_certification.py` pass with `de_bayern` included in the `station_codes.json` set.
3. **Shared-engine `start_extension`, retrieval behavior modules, and tests (`port/de-bayern`):**
   - `tests/test_internal_window_planning.py` verifies `WindowDeclaration.start_extension` validation and per-chunk rendered `start` extension with unextended disjoint `RenderedWindow.bounds` on inclusive `DATE` `capped-span` windows.
   - `config.py`, `fetch.py`, and `parse.py` pass unit tests and genuine retained-witness replay tests (`tests/test_de_bayern_retrieval.py`) verifying:
     - 5-year daily (or evidence-adjusted) and 31-day start-extended (`start_extension=timedelta(days=1)`, `fetch_padding=timedelta(0)`) sub-daily window planning and `DD.MM.YYYY` query formatting;
     - multi-chunk summer boundary continuity (for example `2024-05-01..2024-07-01` across the `2024-05-31`/`2024-06-01` chunk seam), confirming `00:00..00:45` is preserved on both the initial day and the seam day with zero cross-chunk duplicates after clipping to disjoint `RenderedWindow.bounds`;
     - single-GET shared co-acquisition and `parse_group` decoding across `mean`/`max`/`min` for all 3 daily themes (including WT's `Wassertemperatur [°C]` column 2 header);
     - explicit `value=None` (`published_null`) preservation for `--` cells and verbatim native `cm` emission of negative stage (converted to `m` via `* 0.01` by the shared engine without `< 0` filtering);
     - chronological ordering and duplicate-timestamp preservation;
     - `OutcomeStatus.SUCCESS` (`coverage="interval"`, zero synthetic DST warnings) on retained spring (`31.03.2024`) and autumn (`27.10.2024`) DST transition witnesses across regions/themes;
     - exact distinction between `OutcomeStatus.EMPTY` (verified empty-window witnesses), `OutcomeStatus.FAILED` + `source.unsupported_structure` (malformed HTML / unexpected headers / error pages), per-pair `OutcomeStatus.UNRESOLVED` with partial-batch isolation for valid uncatalogued or theme-ineligible pairs, and `FatalContractError` on malformed `station_id` or unknown `product_id`;
     - `known_series` reuse preserving station-level stage `vertical_datum` (including `24118355` `SOURCE_SILENT`) and attached `de_bayern.series` `AnnotationBundle` (`is_virtual_gauge`, `operator`);
     - `declaration.py` remains `CatalogueOnly`.
   - `--logic-only` contract suites, `scripts/generate_reference.py --check`, `ruff check`, `ruff format --check`, and `ty check src` all pass cleanly on merged `port/de-bayern`.

---

## Remaining Risks and Open Implementation Details

- **Server-side response caps or slow rendering on 5-year daily / 32-calendar-day start-extended sub-daily windows:** Unverified until the Step 4 probe runs; if truncation or server timeouts occur, reduce the declared chunk size based on probe evidence rather than assuming 5 years / 31 days.
- **Exact GKD Bayern empty-window and invalid-parameter HTML markup:** GKD may render an empty `<table class="tblsort"><tbody></tbody></table>`, omit the table with a German notice such as `"Es liegen keine Daten vor"`, or return a non-200 status. Exact empty vs. error detection predicates in `parse.py` must be grounded verbatim in the Step 4 probe captures.
- **Internal implementation discretion:** Helper/dataclass naming across `config.py`, `fetch.py`, and `parse.py`, exact JSON key names inside `station_codes.json`, and test organization inside `tests/test_de_bayern_retrieval.py` remain open to the implementing agent as long as the contracts above are satisfied.
