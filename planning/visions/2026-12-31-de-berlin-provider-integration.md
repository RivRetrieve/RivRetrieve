# Germany (Berlin) Wasserportal Berlin (`de_berlin`) — Step 5: Provider integration

- **Program:** `RivRetrieve/RivRetrieve#338` (tracked in `#870`)
- **Effort issue:** `RivRetrieve/RivRetrieve#1829` — *Germany (Berlin) port: 5. Provider integration*. Implementing and verifying this vision completes `#1829` and authorizes closing `#1829` on verified delivery on `port/de-berlin`.
- **Target branch:** `port/de-berlin` (**never `main`**; zero shared-engine `src/` modifications).
- **Prior steps:** Step 1 (`#1834`, closed), Step 2 (`#1830`, closed), Step 3 (`#1828`, closed), Step 4 (`#1832`, closed; `port/de-berlin` at `461f53a0`).
- **Guide:** [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#5-provider-integration).

## Desired outcome

Promote `de_berlin` from `CatalogueOnly()` to a complete, lazy-loaded `LiveStages` provider working end-to-end through RivRetrieve's public discovery and retrieval APIs (`rr.providers()`, `rr.find()`, `rr.metadata()`, `rr.fetch()`, `result.to_polars(annotations=...)`) across all **15** surface-water products (`3` stage, `5` discharge, `7` water temperature) and all **118** hosted stations, with **zero shared-engine edits** and strict `TID251` compliance.

## Architecture and implementation contract

1. **Columnar Polars parser (`src/rivretrieve/_internal/providers/de_berlin/parse.py`):**
   - Implement `parse(payload: Payload, config: ProviderConfig) -> ParsedSeries` (single-consumer payloads) and `parse_group(payload: Payload, pair_payloads: Mapping[tuple[str, ProductId], Payload], config: ProviderConfig) -> dict[tuple[str, ProductId], ParsedSeries]` (multi-consumer coalesced CSV payloads, implementing `SharedParseProvider` so daily `owt` min/mean/max and monthly `odf`/`wdf`/`owt` min/mean/max decode response bytes **once** and drop intermediate decoded structures before returning).
   - Build frames column-wise with `build_rows_frame` from `rivretrieve._internal.provider_series` (empty-input short-circuits, parallel typed column lists, never `list[dict]`).
   - Build `de_berlin.observation` observation annotations column-wise with `build_observation_annotations` (`ObservationAnnotationTable.from_measured_rows`) on measured rows for min/max products carrying `Zeitpunkt Minimum` / `Zeitpunkt Maximum` (`water_temperature_daily_min`/`max`, `discharge_monthly_min`/`max`, `water_temperature_monthly_min`/`max`); attach `AnnotationBundle.empty()` on mean and 15-min products.
   - Reuse catalogue series identities via `resolve_source_series(station_id, product_id, known_series=payload.known_series)` (`reuse_known_series`).
   - Enforce every Step 3 & Step 4 semantic and structural contract:
     - **Encoding:** Decode CSV and WaterML XML bytes strictly as `iso-8859-15` via `decode_wasserportal_bytes`.
     - **CSV parsing (`smode=c`):**
       - Reject 0-byte bodies, HTML error pages, missing/unexpected header columns, or mismatched unit header (`Wasserstand in m+NHN`, `Durchfluss in m³/s`, `Wasssertemperatur in °C` / `Wassertemperatur in °C`) via `UnsupportedSourceStructureError` (`OutcomeStatus.FAILED`, issue code `source.unsupported_structure`).
       - Support daily `tw` (`Datum;Tagesmittelwert` for `odf`/`wdf`; `Datum;Tagesminimum;Zeitpunkt Minimum;Tagesmittelwert;Tagesmaximum;Zeitpunkt Maximum` for `owt`), monthly `mw` (`Jahr;Monat;Monatsminimum;Zeitpunkt Minimum;Monatsmittelwert;Monatsmaximum;Zeitpunkt Maximum` mapping German month names `Januar`..`Dezember` to `YYYY-MM-01`), and 15-min `ew` (`Datum;Einzelwert` with `"dd.mm.yyyy HH:MM"`).
       - Parse German decimal commas (`"," -> "."`), validate finite floats, mask `-777` (and `round(Pegelnullpunkt - 7.77, 2)` on stage `ew`), and preserve genuine negative reverse-canal discharge.
     - **WaterML 2.0 XML parsing (`smode=x`, stage `tw` and `mw`):**
       - Transcode `iso-8859-15` bytes to UTF-8 / strip encoding mismatch before `xml.etree.ElementTree.fromstring`; validate `<wml2:uom uom='m+NHN'/>`; reject malformed or non-WaterML XML via `UnsupportedSourceStructureError`.
       - Parse `YYYY-MM-DD` date prefix from `<wml2:time>` (ignoring the misleading `+00:00` offset; normalizing `mw` dates to first-of-month `YYYY-MM-01`).
       - Mask stage values via `is_missing_stage_value(val, pegelnullpunkt_m=station_routing_metadata()[station_id].pegelnullpunkt_m)` (`-777` and `round(PNP - 7.77, 2)`).
     - **Summer DST duplicate rows (`tw`/`mw`):** Collapse identical calendar-date/month duplicates via `deduplicate_calendar_rows`; fail closed with `UnsupportedSourceStructureError` (`source.unsupported_structure`) if conflicting values ever occur.
     - **15-min `ew` cadence check:** Inspect parsed timestamps via `is_ew_fifteen_minute_cadence`; if a validly parsed `ew` response carries non-15-min cadence (such as daily-only `86,400 s` WSV `wdf` `ew` at `582720`), emit `OutcomeStatus.UNSUPPORTED` with an `INCOMPLETE` inventory and zero observation rows (never mislabeling daily rows as `PT15M`).
     - **Empty responses:** Valid header-only CSV (`0` data rows), valid WaterML XML (`0` `<wml2:point>`), or responses where all rows are masked (`-777` / `PNP - 7.77`) emit `OutcomeStatus.EMPTY` with `InventoryCompleteness.COMPLETE` over the requested window.
     - **Malformed responses:** Internal CSV/XML decoders raise `UnsupportedSourceStructureError`; `parse()` and `parse_group()` **must catch `UnsupportedSourceStructureError`** and return per-consumer `ParsedSeries` carrying `OutcomeStatus.FAILED` with an `INCOMPLETE` inventory and an error `Issue(code="source.unsupported_structure", ...)` (because the shared driver/scheduler does not catch `UnsupportedSourceStructureError` outside `parse_mapped_*`, catching at `parse()`/`parse_group()` guarantees malformed payloads isolate cleanly to affected consumers without crashing sibling stations in a multi-station batch).

2. **Lazy `LiveStages` plugin registration (`src/rivretrieve/_internal/providers/de_berlin/plugin.py`):**
   - Promote `PLUGIN.observations` from `CatalogueOnly()` to `LiveStages(stages_loader=_load_stages)`.
   - Keep `plugin.py` strictly free of eager `config`, `fetch`, `parse`, `catalogue_build`, `generate_catalogue`, or `origins` imports so `rr.providers()` and catalogue discovery never import runtime parsing modules (verified by `tests/test_catalogue_lazy_pushdown.py` and `tests/test_provider_architecture_contracts.py`).
   - Inside `_load_stages()`, return a stages class declaring `observation_source = "live"`, `config = _config()`, `window_declarations = _window_declarations()`, `request_planner = DeBerlinRequestPlanner(interpret_payload=_parse, interpret_group=_parse_group)`, `parse = staticmethod(_parse)`, and `parse_group = staticmethod(_parse_group)`.
   - Preserve `SERVICE_ID = "de_berlin.wasserportal_berlin"` and `_WASSERPORTAL_POLICY` (`PublisherServicePolicy`) unchanged.
   - No direct HTTP client imports (`requests`, `urllib`, `httpx`) anywhere in runtime provider modules (`TID251` compliant).

3. **Focused source-independent tests (`tests/test_de_berlin_parse.py`, `tests/test_de_berlin_public.py`, and shared contract enrollments if needed):**
   - `tests/test_de_berlin_parse.py`: Unit tests covering all 3 parameter families and 3 granularities (stage XML `tw`/`mw` & CSV `ew`, discharge CSV `tw`/`mw`/`ew`, water temperature CSV `tw`/`mw`/`ew`), ISO-8859-15 decoding, `"Wasssertemperatur in °C"` header, `PNP - 7.77` vs `-777` vs negative reverse discharge, multi-column `parse_group` single-decode separation + `occurrence_timestamp` annotations (confirming `water_temperature_daily_mean` reads `Tagesmittelwert`, not `Tagesminimum`), lossless summer-DST dedup + fail-closed conflict (`source.unsupported_structure`), WSV `wdf` `ew` daily-cadence `OutcomeStatus.UNSUPPORTED`, header-only CSV & 0-point XML `OutcomeStatus.EMPTY`, all-`-777` `OutcomeStatus.EMPTY`, 0-byte CSV / HTML error / malformed XML `source.unsupported_structure`.
   - `tests/test_de_berlin_public.py`: End-to-end public API integration tests using `tests/_synthetic/` / stubbed `HttpClient` transport covering `rr.providers()`, `rr.find(provider="de_berlin")`, `rr.fetch(...)` across Land Berlin (`ows`/`odf`/`owt`), WSV (`wws`/`wdf`), and Land MV (`wws`/`wdf`), multi-product coalescing to 1 HTTP request, `result.to_polars(annotations=...)` returning `occurrence_timestamp`, 15-min long-span omitted-`sdatum` behavior, WSV daily `wdf` `ew` `UNSUPPORTED` alongside successful sibling stations, and HTTP 500 partial-failure isolation in a multi-station batch.
   - Update any shared registry/contract test expectations that enumerate live vs. catalogue-only providers (only in `tests/`, zero shared-engine `src/` edits).

## Verification criteria

- `pytest -q --logic-only tests/test_de_berlin_parse.py tests/test_de_berlin_public.py tests/test_de_berlin_fetch.py tests/test_de_berlin_series.py tests/test_de_berlin_catalogue.py tests/test_provider_architecture_contracts.py tests/test_catalogue_lazy_pushdown.py tests/test_package.py tests/test_provider_service_policies.py` all pass.
- `ruff check src tests` (including `TID251`), `ruff format --check src tests`, `ty check src/rivretrieve/_internal/providers/de_berlin`, and `docs/scripts/metadata_fields.py --check` all pass.
- Zero shared-engine `src/` files modified on `port/de-berlin`.
