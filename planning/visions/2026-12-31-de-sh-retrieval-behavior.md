# Germany (Schleswig-Holstein, LfU SH Pegel `de_sh`): Step 4 — Retrieval behavior

- **Associated Effort issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1776 (this vision explicitly designates `#1776` for completion once all Step 4 public and private deliverables, verification gates, and PR merges succeed; publishing this vision alone leaves `#1776` open)
- **Parent Program:** https://github.com/RivRetrieve/RivRetrieve/issues/1301 (tracked in `#870`, which stays `- [ ] 🚧` until Step 8 merges `port/de-sh` into `main`)
- **Target branches:** `RivRetrieve/RivRetrieve` → **`port/de-sh`** (never `main`); `RivRetrieve/verification-evidence` → **`main`**
- **Prior completed Efforts:**
  - Step 1 (`#1774`, closed): `planning/visions/2026-12-31-de-sh-source-scope-and-access.md` (`8d5f54c8`), private PR `RivRetrieve/verification-evidence#340` (`f1f4024`), collection `de_sh-access-2026-12-31-v1` (release `505198415`).
  - Step 2 (`#1770`, closed): `planning/visions/2026-12-31-de-sh-station-catalogue-and-metadata.md` (`c726c332`), public PR `#1794` (`6f51ca8e`), private PR `RivRetrieve/verification-evidence#343` (`291b526f`), collection `de_sh-catalogue-native-2026-12-31-v1` (release `505253466`).
  - Step 3 (`#1775`, closed): `planning/visions/2026-12-31-de-sh-series-identity-and-physical-meaning.md` (`3437365a`), public PR `#1810` (`d1fc51ee`), private PR `RivRetrieve/verification-evidence#346` (`52189251`), collection `de_sh-series-2026-12-31-v1` (release `505349341`).

---

## 1. Desired outcome and why it matters

Steps 1–3 established `de_sh`'s Format v4 station catalogue (`514` stations, `735` station-product pairs across `abfluss` and `wasserstand`), its response-discovered 1:N series identity and physical-meaning module (`series.py` across `mw`, `ew`, `thw`, `tlw`), and its slot-level observation annotation schemas (`annotations.py`), while keeping `plugin.py` at `CatalogueOnly()`.

Step 4 builds and verifies `de_sh`'s live acquisition planning and payload-parsing contract (`config.py`, `fetch.py`, `parse.py`) under [Step 4 of `docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#4-retrieval-behavior) so full-history static CSVs on `https://hsi-sh.de` are requested politely and decoded without silently dropping rows, masking `HTTP 404` or header-only responses as permanently empty, or fabricating coverage beyond published archive bounds. Keeping `plugin.py` at `CatalogueOnly()` during Step 4 isolates retrieval and parsing contracts from Step 5 (`#1769`) public `LiveStages` integration.

---

## 2. Verified `hsi-sh.de` retrieval facts (`2026-12-31`)

Live read-only checks against `https://hsi-sh.de/pegel/download/` (`1.5 s` serial spacing, `User-Agent: RivRetrieve`) plus Steps 1–3 retained evidence established:

1. **Deterministic unwindowed static CSV route:**
   - All `841/841` CKAN CSV resource URLs in `de-sh-ckan-lfu-pegel-all` strictly match `https://hsi-sh.de/pegel/download/{station_id}_{q|w}_messwerte.csv` (`abfluss` → `q`, `wasserstand` → `w`), with every retained `station_id` matching `^\d{6}$`. No runtime CKAN lookup is required.
   - Query strings are ignored: `GET https://hsi-sh.de/pegel/download/114396_q_messwerte.csv?start=2020-01-01&end=2020-01-02` returned the byte-identical full static file (`16,608 B`, SHA-256 `04eb3903395c6a5806c692d3c2bc75ac2d559fd2549e87978123359e45f4ac1a`) as the unparameterized download.
   - File sizes remain small (`11 KB`–`~2 MB`, up to `~57,000` rows for 42-year semi-diurnal tidal gauges); no pagination, window subdivision, or cross-product shared payload decoding applies (`_q` and `_w` are independent files).
2. **Apache batch-export headers and trailing `"null"` rows:**
   - Valid CSVs return `HTTP 200`, `Content-Type: text/csv`, `Last-Modified` (daily Apache batch export, e.g., `Wed, 30 Dec 2026 11:10–11:13 GMT`, even on `stillgelegt` gauges), `ETag`, `Cache-Control: max-age=172800, public, must-revalidate`, and `Accept-Ranges: bytes`.
   - Both active (`114069_q`: last row `2026-12-30 00:00:00;null;0;mw`) and retired (`114396_q`: last row `1997-10-31 00:00:00;null;0;mw`) CSVs routinely end with an explicit `"null"` unmeasured slot.
   - `114511` (*Bottschlotter See*, the Null-Island-coordinate station in `catalogue/stations.parquet`) serves a valid `HTTP 200` `11,002 B` `ew` stage CSV (`114511_w_messwerte.csv`, `366` lines ending `2001-10-31 01:00:00;382;0;ew`).
3. **HTTP 404 and crawler policy:**
   - Both a catalogued `wasserstand`-only station requested with `_q` (`114551_q_messwerte.csv`) and a nonexistent station (`999999_q_messwerte.csv`) return an identical plain Apache `HTTP 404` HTML page (`272 B`, `Content-Type: text/html; charset=iso-8859-1`).
   - `https://hsi-sh.de/robots.txt` returns `HTTP 404` (`de-sh-hsi-robots-txt`), and no numeric rate limit is published for `hsi-sh.de`. (`opendata.schleswig-holstein.de`'s `Crawl-delay: 10` applies only to offline catalogue capture.)

---

## 3. Settled decisions

### 3.1 Runtime configuration, windowing, and policy baseline (`config.py`)

- **Typed route coordinates & station ID validation:**
  - Define frozen `DeShRouteCoordinates(product_id, suffix)` mapping `abfluss` ↔ `"q"` and `wasserstand` ↔ `"w"` (rejecting unsupported combinations with `FatalContractError`).
  - Define `validate_station_id(station_id)` enforcing strict 6-digit ASCII (`len(station_id) == 6 and station_id.isascii() and station_id.isdigit()`, matching `^[0-9]{6}$`, raising `FatalContractError` otherwise so non-ASCII Unicode digits are rejected).
- **Provider configuration:**
  - `ProviderConfig.zone = ZoneValue("unknown")` (because `abfluss` is `time_zone=SOURCE_SILENT` while `wasserstand` carries explicit per-row `"+01:00"`).
  - `ProductConfig`: `Unit.M3_S` for `abfluss`, `Unit.CM` for `wasserstand`; `semantics = UnknownTemporalSupport()` for both products (each product can carry `mw`, `ew`, `thw`, or `tlw` dynamically).
  - **`ProviderConfig.cache = None`:** static CSVs are re-exported daily and contain revisable `status=0` (*nicht qualitätsgesichert*) rows, with no legal client-retention cap; avoid silent hidden caching.
- **Unwindowed whole-record window declaration:**
  - Declare `WindowDeclaration(WindowGranularity("none"), WindowRenderingVocabulary.NONE, StopConvention.INCLUSIVE)` (keeping the engine's default `fetch_padding=None` → `±2 days`, **not** `fetch_padding=timedelta(0)`) for both products (`TimeAxis.NATIVE`), matching `de_rlp`, `at_ehyd`, and `uk_nrfa`. Because `ProductConfig.semantics` is `UnknownTemporalSupport()` and offline placeholders carry `SOURCE_TIMESTAMP`, omitting `fetch_padding=timedelta(0)` costs zero extra HTTP requests while guaranteeing `payload.fetch_window` always covers `00:00:00` of `request.window.start.date()` for intraday queries that response-discover `mw` (`CALENDAR_DATE`), letting the shared driver clip final rows, annotations, and outcomes back to each stream's exact physical `RequestedWindow`.
- **Operating policy baseline:**
  - Define `SERVICE_ID = "de_sh.hsi"` and the conservative `PublisherServicePolicy` baseline for `https://hsi-sh.de` (`minimum_interval_seconds=1.0`, `max_in_flight=1`, `timeout_seconds=60.0`). During Step 4 this baseline lives in `config.py` while `plugin.py` stays `CatalogueOnly()`; in Step 5, move the `PublisherServicePolicy` definition directly into `plugin.py` (never import `config.py` eagerly from `plugin.py` so `plugin.py`'s lazy-import contract holds).

### 3.2 Acquisition planning (`fetch.py`)

- Implement `DeShRequestPlanner` following the `SourceRequestPlanner` contract:
  - `plan_lookups(...)` returns `()`.
  - `plan_observations(...)` rejects unexpected non-empty `need.rendered` with `FatalContractError`, validates `station_id` and `DeShRouteCoordinates`, filters `need.known_series` via `concrete_known_series(need.known_series)` **before** calling `failure_targets_for_consumers(...)` (so offline `published_id=None` placeholders fall back to `SourceRequestTarget(station, product)` instead of leaking into `result.source_series` on `HTTP 404` / transport failure, while concrete response-discovered series remain preserved), and plans one independent anonymous HTTPS `GET https://hsi-sh.de/pegel/download/{station_id}_{suffix}_messwerte.csv` per `(station, product)` consumer need (`ReplaySafety.SAFE`, `headers={"Accept": "text/csv,*/*"}`, `service_id=SERVICE_ID`, `fetch_window=need.fetch_window`, `interpret_payload=parse`).
- **HTTP 404 classification:** Do **not** declare a `response_meanings` override coercing `HTTP 404` to `SourceResponseMeaning.NO_OBSERVATIONS`. Keep `HTTP 404` as **`OutcomeStatus.FAILED`** so removed/moved CSV files for catalogued stations surface explicitly as bounded per-pair failures rather than being masked as non-fatal unresolved/empty responses.

### 3.3 Payload parsing, archive coverage bounds, clipping, and annotations (`parse.py`)

Implement `parse(payload: Payload, provider_config: ProviderConfig) -> ParsedSeries` reusing `series.py` (`parse_observation_csv` / shared parsing core, `concrete_known_series`, `reuse_known_series`) and `annotations.py` (`ObservationAnnotationTable.from_slot_rows` + `AnnotationBundle.merge_sorted`), keeping Step 3's certified catalogue declarations unchanged unless needed:

1. **Contract validation vs. structural failures:**
   - Caller/payload contract violations (`len(payload.station_products) != 1`, invalid `station_id`, missing/mismatched `DeShRouteCoordinates` vs `provider_config.products[product]`) raise `FatalContractError`.
   - Catch `UnsupportedSourceStructureError` from CSV decoding/validation and emit a bounded per-pair `OutcomeStatus.FAILED` outcome (`series_id=None`, `window=fetch_window`) plus a canonical `Issue(severity="error", code="source.unsupported_structure", ...)` so sibling stations/products survive.
2. **Header-only (`0`-row) CSV:**
   - Emit **`OutcomeStatus.UNRESOLVED`** + **`InventoryCompleteness.INCOMPLETE`** over `fetch_window` with an explicit reason, zero rows, and `AnnotationBundle.empty()`. Never claim `OutcomeStatus.EMPTY` + `COMPLETE` on a `0`-row CSV.
3. **Populated CSV (1 or more response-discovered `valueType` streams):**
   - **File-level archive bounds across all slots:** Compute `file_first_start` and `file_last_end` across **all** CSV rows in the file (including `"null"` unmeasured slots across all present `valueType` streams), aligning `mw` slots to `CALENDAR_DATE` (`00:00:00`..`23:59:59.999999`) and `ew`/`thw`/`tlw` slots to exact `SOURCE_TIMESTAMP`.
   - **Unrestricted pair scope on `InventorySnapshot`:** Construct `InventorySnapshot.scope` as the unrestricted pair scope `SeriesScope(provider_ids=(str(PROVIDER_ID),), station_ids=(station,), product_ids=(str(product),))` (rather than copying a narrowed `payload.scope`), because a single LfU SH CSV always establishes complete pair membership across all `valueType` streams and matches both `ALL` and predicated scopes under `driver/reuse.py`.
   - **Requested window strictly after published archive (`file_last_end < window.start`):**
     Emit **`OutcomeStatus.UNRESOLVED`** (for each discovered stream) + **`InventoryCompleteness.INCOMPLETE`** over `fetch_window`, zero rows, and `AnnotationBundle.empty()`. Never fabricate `EMPTY` past the latest published row on retired or lagging stations.
   - **Overlapping or preceding archive (`file_last_end >= window.start`):**
     - Set `covered_window = SeriesWindow(start=min(window.start, file_first_start), end=file_last_end, axis=TimeAxis.NATIVE)`.
     - Clip each discovered stream's measured rows **and** slot annotations (measured + unmeasured `"null"` slots) to `[window.start, window.end]` (using each stream's `time_zone` and rebuilding `ObservationAnnotationTable.from_slot_rows` aligned to the clipped measured rows, merged across streams via `AnnotationBundle.merge_sorted`). Emit an unmeasured-only stream's clipped slot table whenever unmeasured slots fall inside `[window.start, window.end]`, and `AnnotationBundle.empty()` only when zero clipped slots fall in the window.
     - Stamp `RowsSchema` columns (`station_id`, `product_id`, `time`, `value`, `time_zone`, `series_id`, `facts_id`, `source_unit`) matching each stream's `SourceSeries` and `PhysicalFacts` (`"m3/s"` for `abfluss`, `"cm"` for `wasserstand`).
     - Emit one `InventorySnapshot(completeness=InventoryCompleteness.COMPLETE, window=covered_window, origin="response", ...)` listing all discovered streams in the file as `members` and `member_facts`.
     - For each discovered stream:
       - Emit primary interval `RetrievalOutcome(window=covered_window, status=OutcomeStatus.SUCCESS if clipped_measured_rows > 0 else OutcomeStatus.EMPTY, coverage="interval", ...)`. On mixed `ew`+`mw` stations (such as `114488_w`, where `ew` spans `1994–2016` and `mw` spans `2016–2026`) queried in `2020–2025`, `mw` emits `SUCCESS`, `ew` emits `EMPTY` over the file's covered archive span, and no spurious `UNRESOLVED` downgrades the `COMPLETE` snapshot.
       - Whenever `window.end > file_last_end`, compute `post_start = max(window.start, file_last_end + timedelta(microseconds=1))` (which naturally advances `mw`'s `23:59:59.999999` to the next calendar day `00:00:00` and `SOURCE_TIMESTAMP` by `+1 µs`) and, guarded by `if post_start <= window.end:`, emit a disjoint post-tail **`OutcomeStatus.UNRESOLVED`** outcome for `[post_start, window.end]`.
   - Verify `validate_bundle_for_result(parsed.annotations, ...)` holds on all mixed, single-stream, unmeasured-only, and clipped outputs.

### 3.4 Bounded Step 4 private evidence and tests

- **Private (`RivRetrieve/verification-evidence`, targeting `main`):**
  - Capture, publish, and independently SHA-256 parity-verify (`archive fetch`) a 4-acquisition boundary collection **`de_sh-retrieval-2026-12-31-v1`** (polite serial `>= 1.3 s`, `User-Agent: RivRetrieve`):
    1. `de-sh-114396-q-params-csv`: `https://hsi-sh.de/pegel/download/114396_q_messwerte.csv?start=2020-01-01&end=2020-01-02` (`HTTP 200`, proving query parameters are ignored and response is byte-identical to `de-sh-114396-q-csv`),
    2. `de-sh-114551-q-404`: `https://hsi-sh.de/pegel/download/114551_q_messwerte.csv` (`HTTP 404` HTML on a catalogued `wasserstand`-only station),
    3. `de-sh-999999-q-404`: `https://hsi-sh.de/pegel/download/999999_q_messwerte.csv` (`HTTP 404` HTML on a nonexistent station),
    4. `de-sh-114511-w-csv`: `https://hsi-sh.de/pegel/download/114511_w_messwerte.csv` (`HTTP 200` `ew` stage CSV for the Null-Island-coordinate station *Bottschlotter See*).
  - Register `de_sh-retrieval-2026-12-31-v1` in `inventory/collections.json`, add `maintenance/observations/de_sh/retrieval` in `archive/test_bindings.py` binding Steps 1, 3, and 4 witnesses, and extend `research/de-sh-source-access.md` with Step 4 findings.
- **Public (`RivRetrieve/RivRetrieve`, targeting `port/de-sh`):**
  - Add `src/rivretrieve/_internal/providers/de_sh/config.py`, `fetch.py`, and `parse.py`.
  - Keep `src/rivretrieve/_internal/providers/de_sh/plugin.py` at **`CatalogueOnly()`** (`service_policies=()`).
  - Add `tests/test_de_sh_retrieval.py` covering:
    - Unit tests: `config()` / `window_declarations()` (verifying default `fetch_padding=None` so intraday requests cover `00:00:00` for response-discovered `mw`) / `DeShRouteCoordinates` / `validate_station_id` (including rejecting non-ASCII Unicode digits), `DeShRequestPlanner` (URLs, `ReplaySafety.SAFE`, rejecting non-empty `rendered`, `HTTP 404` remaining `FAILED` without `response_meanings`, offline placeholder `known_series` producing `SourceRequestTarget` `series_id=None` while preserving concrete series targets, per-consumer failure isolation), `parse()` across populated single-stream, mixed `ew`+`mw`, tidal `thw`+`tlw`, pre-record covered (`EMPTY`/`COMPLETE`) + internal gap + post-tail `UNRESOLVED`, retired post-archive-only `UNRESOLVED`/`INCOMPLETE`, header-only `0`-row `UNRESOLVED`/`INCOMPLETE`, unmeasured-only window slot annotations, unrestricted pair `InventorySnapshot.scope`, `validate_bundle_for_result`, `concrete_known_series` placeholder filtering, `FatalContractError` on caller/payload contract violations, and `UnsupportedSourceStructureError` → bounded `OutcomeStatus.FAILED` (`source.unsupported_structure`).
    - Recorded replay tests (`@pytest.mark.recorded("maintenance/observations/de_sh/retrieval")`) replaying `parse()` and `DeShRequestPlanner` directly against retained multi-office CSVs (`114069`, `114200`, `114396`, `114488`, `114535`, `110046`, `114546`, `114511`), query-param byte parity (`114396_q` vs `?start=...&end=...`), and `HTTP 404` HTML witnesses (`114551_q`, `999999_q`).

---

## 4. Scope boundaries and explicit exclusions

- **In scope:** Step 4 (`#1776`) — `config.py`, `fetch.py`, `parse.py`, `tests/test_de_sh_retrieval.py`, private boundary collection `de_sh-retrieval-2026-12-31-v1`, `maintenance/observations/de_sh/retrieval` test bindings, and Step 4 notes in `research/de-sh-source-access.md`.
- **Out of scope (deferred to later Efforts):**
  - Promoting `plugin.py` to `LiveStages(stages_loader=...)`, attaching `service_policies` on `PLUGIN`, syncing generated policy/reference docs, and public `rr.fetch(...)` integration tests (Step 5, `#1769`).
  - Step 6 verification & E-STREAMS hydrological cross-checks (`#1773`), Step 7 user documentation (`#1771`), and Step 8 manual final review (`#1772`).
  - Any shared-engine changes outside `src/rivretrieve/_internal/providers/de_sh/` and `tests/` (if a shared-engine gap arises, stop and handle it via a separate issue/PR on `main` first).
  - Unlisted `hsi-sh.de` portal-only routes (`hsidata/`, `hsidatajahr/`, `stamm_csv/`), excluded marine/groundwater datasets, and offline CKAN/LLUR catalogue rebuilds (unless a `CATALOGUE_BUILD_DECLARATIONS` symbol is modified).

---

## 5. Externally observable evidence of success

1. `RivRetrieve/verification-evidence` PR merged to `main` registering `de_sh-retrieval-2026-12-31-v1` (with `100%` `archive fetch` SHA-256 parity), `maintenance/observations/de_sh/retrieval` test bindings, and Step 4 research notes; `archive validate` and `pytest -q` pass, with independent review finding zero blocking issues.
2. Controlled `verify.py --tests -- tests/test_de_sh_retrieval.py` passes (`status: "passed"`) against the exact `port/de-sh` code SHA and merged `verification-evidence` `main` SHA (executing all unit + `@pytest.mark.recorded` boundary & multi-office replay tests).
3. Local checks (`ruff format --check`, `ruff check`, `ty check`, `docs/scripts/metadata_fields.py --check`, and `--logic-only` `de_sh` + contract suites) pass, zero shared-engine files change (`git diff --name-only origin/main..HEAD -- src/` stays strictly inside `src/rivretrieve/_internal/providers/de_sh/`), `plugin.py` stays `CatalogueOnly()`, and independent code review passes with zero blocking findings.
4. `RivRetrieve` PR is squash-merged into **`port/de-sh`** (never `main`), post-merge verification passes on the fetched `port/de-sh` target commit, Effort `#1776` receives a safe public handoff comment and is closed (`COMPLETED`), `#870` stays `- [ ] 🚧`, and temporary staging/worktree artifacts are cleaned up.

---

## 6. Material risks and open implementation details

- **Reversible implementation choices left to the implementer:** exact helper sharing between `series.py` and `parse.py` (keeping `series.py`'s Step 3 public contracts and certified catalogue untouched so no unnecessary catalogue rebuild is triggered), columnar Polars optimization details for multi-decade `~57k`-row tidal CSVs, and exact test helper layout in `tests/test_de_sh_retrieval.py`.
- **Daily re-exports and `status=0` revisions:** Because LfU SH re-exports CSVs daily with revisable `status=0` rows, `ProviderConfig.cache = None` prevents hidden stale retention; Step 7 user docs should highlight the `status=0` / `status=1` distinction and daily static export cadence.
- **No published rate limit on `hsi-sh.de`:** Conservative `1.0 s` / `max_in_flight=1` pacing avoids stressing the Apache static host; Step 5/6 live runs will verify real-world multi-station throughput and latency.
