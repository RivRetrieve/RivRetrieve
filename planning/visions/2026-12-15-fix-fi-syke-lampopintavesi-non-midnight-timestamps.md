# Fix `fi_syke` `LampoPintavesi` Non-Midnight Timestamps

- **Associated issue:** https://github.com/RivRetrieve/RivRetrieve/issues/1200
- **Completion relationship:** Implementing this vision completes issue #1200. Publishing this document leaves the issue open.

## Problem and Desired Outcome

Fetching historical `fi_syke` surface water temperature (`water_temperature_reported` / `LampoPintavesi`) observations over periods containing non-midnight timestamps fails with:

```text
FatalContractError: Source row contradicts established timestamp anchor 00:00:00
```

`src/rivretrieve/_internal/providers/fi_syke/series.py` currently hardcodes `frequency=known("P1D", ...)`, `clipping_axis=ClippingAxis.CALENDAR_DATE`, and `label_time="00:00:00"` for all three `fi_syke` products (`discharge_reported`, `stage_reported`, `water_temperature_reported`), and `src/rivretrieve/_internal/providers/fi_syke/config.py` hardcodes `semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00:00"))`. When `validate_native_rows()` in `src/rivretrieve/_internal/conversion.py` checks each parsed row's wall-clock time against `fact.label_time`, any `LampoPintavesi` row stamped `07:00:00` or `08:00:00` triggers `FatalContractError`.

**Desired outcome:** Fetching `fi_syke` `water_temperature_reported` (`LampoPintavesi`) over periods with non-midnight or multiple same-day readings succeeds and returns all published timestamps verbatim, with `water_temperature_reported` accurately describing its unestablished frequency and timestamp-level clipping across both runtime descriptions and the republished packaged catalogue.

## Verified Live and Repository Facts

### Live SYKE OData census (`https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.1/odata`, checked 2026-12-15)

Querying `hour(Aika) ne 0 or minute(Aika) ne 0 or second(Aika) ne 0` across all three admitted entity sets (with `hour(Aika) eq 0` independently confirmed to return rows on `Virtaama` and `Vedenkorkeus`):

- **`Virtaama` (`discharge_reported`):** `0` non-midnight rows across the entire entity set.
- **`Vedenkorkeus` (`stage_reported`):** `0` non-midnight rows across the entire entity set.
- **`LampoPintavesi` (`water_temperature_reported`):** `26` non-midnight rows across the entire entity set, all within `2014-10-26` to `2014-11-06`, across 3 stations (`1664`: 22 rows, `1674`: 2 rows, `3094`: 2 rows), stamped `07:00:00` and `08:00:00`:
  - Station `1664`: 3 readings on `2014-10-26` (`00:00:00`, `07:00:00`, `08:00:00`), 2 readings/day on `2014-10-27`–`2014-11-04` (`07:00:00`, `08:00:00`), 1 reading on `2014-11-05` (`07:00:00`), and 2 readings on `2014-11-06` (`00:00:00`, `07:00:00`), reverting to `00:00:00` outside that span.
  - Stations `1674` and `3094`: `2014-11-05T07:00:00`, plus both `2014-11-06T00:00:00` and `2014-11-06T07:00:00`.
- OData `$metadata` declares `(Paikka_Id, Aika)` with `Aika: Edm.DateTime` as the key on all three tables. `TauluKuvaus`, `Suure`, and `Paikka` do not state a reporting frequency or timestamp anchor for any of the three entity sets.

### Repository facts

- `fi_syke/catalogue_series.py` cited in issue #1200 no longer exists; `describe_catalogue()` now lives in `src/rivretrieve/_internal/providers/fi_syke/generate_catalogue.py` (`lines 284-307`) and reuses `physical_facts()` from `src/rivretrieve/_internal/providers/fi_syke/series.py` (`lines 116-142`).
- `PhysicalFacts.check()` in `src/rivretrieve/_internal/source_series.py` (`lines 151-154`) forbids `ClippingAxis.CALENDAR_DATE` unless `frequency == "P1D"` and `ClippingAxis.CALENDAR_MONTH` unless `frequency == "P1M"`, making `ClippingAxis.SOURCE_TIMESTAMP` the only valid axis when `frequency` is unestablished.
- `_validate_product_frequencies()` in `src/rivretrieve/_internal/catalogues/artifact.py` (`lines 351-360`) accepts `"unknown"` in `products.parquet`.
- `_normalize_window_endpoint()` in `src/rivretrieve/_internal/observations.py` (`lines 571-573`) expands date-only strings to `00:00:00` (`start`) and `23:59:59.999999` (`end`), and `src/rivretrieve/_internal/driver/windows.py` pads live fetch windows by ±2 days. Under `ClippingAxis.SOURCE_TIMESTAMP` and `fi_syke`'s existing `ISO_INSTANT` window declaration (`config.py:62-66`), date-only queries such as `start="2014-10-25", end="2014-11-01"` fetch and retain `00:00:00`, `07:00:00`, and `08:00:00` rows on boundary dates, while explicit clock-time queries clip to the requested timestamps.
- `tests/test_fi_syke_retrieval.py` (`lines 382-397`), `tests/test_fi_syke_module.py` (`lines 19-27, 57-76`), and `tests/test_fi_syke_public.py` (`lines 151-196`) assert exact equality between `describe_series()`, `describe_catalogue()`, and the packaged `src/rivretrieve/_internal/providers/fi_syke/catalogue/` tables (`products.parquet`, `physical_facts.parquet`, and `facts_id`).

## Settled Decisions

1. **Update `water_temperature_reported` (`LampoPintavesi`) physical facts, product metadata, and temporal semantics:**
   - In `src/rivretrieve/_internal/providers/fi_syke/series.py`, set `water_temperature_reported` to:
     - `frequency=EvidenceFact(state=EvidenceState.SOURCE_SILENT)`
     - `clipping_axis=ClippingAxis.SOURCE_TIMESTAMP`
     - `label_time=None`
   - Record `frequency="unknown"` for `water_temperature_reported` in `products.parquet` (built by `generate_catalogue.py:build_products()`).
   - In `src/rivretrieve/_internal/providers/fi_syke/config.py`, set `semantics=UnknownTemporalSupport()` for `water_temperature_reported` (matching `fr_hubeau`'s `water_temperature_reported`).
   - Do **not** use per-series or per-response `label_time` inference (unlike `au_bom` in `#1082`): station `1664` mixes `00:00:00`, `07:00:00`, and `08:00:00` within the same day and reverts to `00:00:00` outside that span, so response-time switching would fail on multi-anchor days and break `facts_id` stability across cache/store windows and catalogue parity.
   - Expected public discovery effect: `rr.find(provider="fi_syke", quantity="temperature")` continues to return `water_temperature_reported`, whereas `rr.find(..., frequency="P1D")` no longer matches `fi_syke`'s `water_temperature_reported`.

2. **Leave `discharge_reported` (`Virtaama`) and `stage_reported` (`Vedenkorkeus`) unchanged:**
   - Both retain `frequency=known("P1D", ...)`, `clipping_axis=ClippingAxis.CALENDAR_DATE`, `label_time="00:00:00"`, and `semantics=Daily(DayDefinition("unknown"), DailyLabelTime("00:00:00"))`, preserving the existing timestamp-anchor contract guard backed by zero non-midnight rows across both full tables.

3. **Republish the packaged `fi_syke` catalogue via `verification-evidence`:**
   - Changing `water_temperature_reported`'s `PhysicalFacts` alters its `facts_id` hash and `products.parquet` frequency. Republish `src/rivretrieve/_internal/providers/fi_syke/catalogue/` (`products.parquet`, `physical_facts.parquet`, `source_series.parquet`, `croissant.json`, `provenance.json`, `format.json`, and any other updated catalogue artifacts) through the maintained offline publication workflow governed by `docs/maintenance/evidence.md` so packaged artefacts, runtime `describe_series()`, and catalogue provenance remain consistent and certified.

4. **Add synthetic and genuine recorded regression coverage:**
   - Add `--logic-only` regression coverage exercising `parse()`, `convert()` / `validate_native_rows()`, and public `rr.fetch()` on mixed `00:00:00` / `07:00:00` / `08:00:00` `LampoPintavesi` rows (including same-day multi-row dates, date-only boundary clipping, and explicit sub-day timestamp clipping), plus verify frequency discovery and metadata: `rr.find(provider="fi_syke", frequency="P1D")` matches `discharge_reported` and `stage_reported` while excluding `water_temperature_reported`; `rr.series(rr.find(provider="fi_syke", quantity="temperature"))` reports `frequency=None` and `frequency_state="source_silent"`; and `products.parquet` records `frequency="unknown"` for `water_temperature_reported` (updating `tests/test_fi_syke_module.py:26`).
   - Capture and retain a genuine HTTP recording witness of `LampoPintavesi` for station `1664` covering mixed `00:00:00` / `07:00:00` / `08:00:00` rows in the private `verification-evidence` archive and wire a `@pytest.mark.recorded` regression test replaying it through fetch, parse, and convert. If replaying through public `rr.fetch(..., start="2014-10-25", end="2014-11-01")`, capture the exact padded OData request URL emitted by `rr.fetch()` (since `ReplayTransport` matches exact query parameters and live fetches pad by ±2 days); otherwise replay through `execute_planner_fetch` + `parse` + `convert` matching the recorded query bounds.

5. **Update provider documentation:**
   - Update `docs/providers/fi_syke.md` (including its summary table, intro prose, and product table) so `water_temperature_reported` (`LampoPintavesi`) is documented with unknown frequency instead of `P1D`, and briefly note that while most published readings are midnight-stamped, SYKE's table contains historical non-midnight and multi-reading days returned verbatim. Verify whether any generated docs or doc consistency tests need updates.

## Scope Boundaries and Exclusions

- **In scope:** `fi_syke` product facts/config/catalogue generation for `water_temperature_reported`, packaged `fi_syke` catalogue republication through `verification-evidence`, provider documentation, and synthetic + recorded regression tests.
- **Explicitly out of scope:**
  - Weakening or bypassing `validate_native_rows()`'s `label_time` enforcement in `src/rivretrieve/_internal/conversion.py`.
  - Changing `discharge_reported` or `stage_reported` physical facts, semantics, or timestamp anchors.
  - Modifying `fi_syke/fetch.py` or `fi_syke/parse.py` unless an unforeseen bug surfaces during implementation (both already handle ISO-instant bounds and non-midnight `Aika` timestamps).
  - Deduplicating, dropping, or shifting SYKE's published same-day temperature timestamps.

## Constraints and Open Implementation Choices

- Follow `AGENTS.md` and `docs/maintenance/evidence.md`: use `uv` exclusively; keep controlled/private evidence out of public repositories, logs, and artifacts; review exact RivRetrieve and `verification-evidence` commits before running archive-backed checks and catalogue publication.
- **Open to the implementing agent:**
  - Exact internal representation of `ProductDefinition.frequency` in `src/rivretrieve/_internal/providers/fi_syke/series.py` (for example `str | None` vs `"unknown"` sentinel) and helper factoring across `series.py`, `config.py`, and `generate_catalogue.py`.
  - Exact test function names and placement across `tests/test_fi_syke_*.py`.

## Externally Observable Evidence of Success

1. **Issue #1200 reproducer passes:** Running `rr.fetch(rr.find(provider="fi_syke", station="1664", quantity="temperature"), start="2014-10-25", end="2014-11-01")` (against the genuine retained recording and live service) succeeds with `issues == ()` and preserves all published `00:00:00`, `07:00:00`, and `08:00:00` timestamps verbatim.
2. **Physical facts and catalogue parity:** `describe_series("1664", "water_temperature_reported")` and the packaged `fi_syke` catalogue agree exactly on `series_id`, `facts`, and `facts_id`, with `frequency.state == EvidenceState.SOURCE_SILENT`, `clipping_axis == ClippingAxis.SOURCE_TIMESTAMP`, `label_time is None`, and `products.parquet` recording `frequency == "unknown"` for `water_temperature_reported` while `discharge_reported` and `stage_reported` remain `P1D` / `CALENDAR_DATE` / `"00:00:00"`.
3. **Clipping fidelity:** Date-only requests retain `07:00:00` and `08:00:00` rows on the end date; explicit clock-time requests (for example `2014-10-26T07:30:00` to `2014-10-26T08:30:00`) return only rows within that clock interval.
4. **Checks pass:**
   - Source-independent suite and static checks: `uv run pytest --logic-only`, `uv run ruff check`, `uv run ruff format --check`, and `uv run ty check src`.
   - Archive-backed verification via `verification-evidence`: catalogue rebuild/origin certification checks for the republished `fi_syke` catalogue and `@pytest.mark.recorded` checks including the new station `1664` witness.
