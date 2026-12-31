# Germany (Berlin) Wasserportal Berlin (`de_berlin`) — Step 3: Series identity and physical meaning

- **Program:** `RivRetrieve/RivRetrieve#338` (tracked in `#870`)
- **Effort issue:** `RivRetrieve/RivRetrieve#1828` — *Germany (Berlin) port: 3. Series identity and physical meaning*. Implementing and verifying this vision completes `#1828` and authorizes closing `#1828` on verified delivery on `port/de-berlin`.
- **Target branch:** `port/de-berlin` (**never `main`**; zero shared-engine `src/` modifications).
- **Prior steps:** Step 1 (`#1834`, closed; `de_berlin-access-2026-12-31-v1`) and Step 2 (`#1830`, closed; `de_berlin-catalogue-2026-12-31-v1`, `de_berlin-catalogue-native-2026-12-31-v1`, certified Format v4 catalogue on `port/de-berlin` at `df97c526`).
- **Guide:** [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#3-series-identity-and-physical-meaning).

## Desired outcome

Finalize the exact `SourceIdentity`, `PhysicalFacts`, missing-value sentinel rules, encoding/deduplication invariants, cadence mismatch handling, and declared `AnnotationSchema` for all **15** `de_berlin` surface-water products so that:

1. Catalogue publication (`src/rivretrieve/_internal/providers/de_berlin/catalogue/`), offline unit tests, and later Steps 4–5 live retrieval/parsing share one evidence-backed semantic contract.
2. Every adopted physical fact cites retained verification witnesses in `RivRetrieve/verification-evidence` (extended with a fresh Step 3 collection `de_berlin-series-2026-12-31-v1`), every source-silent temporal fact remains honestly `EvidenceState.SOURCE_SILENT`, and non-applicable vertical fields on discharge and water-temperature products remain `EvidenceFact()` (`EvidenceState.NOT_ESTABLISHED`).
3. No shared-engine code outside `src/rivretrieve/_internal/providers/de_berlin/` is modified.

## Settled product & physical-meaning contract (15 products)

All 15 Step 2 products remain in scope across the 3 parameter families (`3` stage, `5` discharge, `7` water temperature; whole-meter-rounded `stage_monthly_min` and `stage_monthly_max` remain excluded):

| Family | Products (`product_id`) | Upstream `thema` / `sreihe` / format | Native `source_unit` | `normalized_unit` | `frequency` | `statistic` | `clipping_axis` | Vertical reference / datum |
|---|---|---|---|---|---|---|---|---|
| Stage (3) | `stage_daily_mean`, `stage_monthly_mean`, `stage_15min` | Land Berlin `ows` / WSV & Land MV `wws`; `tw`/`mw` via **WaterML XML (`smode=x`)** (`0.01 m`), `ew` via **CSV (`smode=c`)** (`0.01 m`) | `"m+NHN"` | `"m"` | `P1D`, `P1M`, `PT15M` | `mean`, `mean`, `mean` | `CALENDAR_DATE`, `CALENDAR_MONTH`, `SOURCE_TIMESTAMP` | `vertical_reference = KNOWN("above_sea_level")`, `vertical_datum = KNOWN("NHN")` |
| Discharge (5) | `discharge_daily_mean`, `discharge_monthly_min`, `discharge_monthly_mean`, `discharge_monthly_max`, `discharge_15min` | Land Berlin `odf` / WSV & Land MV `wdf`; **CSV (`smode=c`)** | `"m³/s"` | `"m3/s"` | `P1D`, `P1M`, `PT15M` | `mean`, `min`/`mean`/`max`, `mean` | `CALENDAR_DATE`, `CALENDAR_MONTH`, `SOURCE_TIMESTAMP` | `EvidenceFact()` (not applicable) |
| Water temperature (7) | `water_temperature_daily_min`, `water_temperature_daily_mean`, `water_temperature_daily_max`, `water_temperature_monthly_min`, `water_temperature_monthly_mean`, `water_temperature_monthly_max`, `water_temperature_15min` | Land Berlin `owt` (both `ows` and `owq` stations); **CSV (`smode=c`)** | `"°C"` | `"degC"` | `P1D`, `P1M`, `PT15M` | `min`/`mean`/`max`, `min`/`mean`/`max`, `mean` | `CALENDAR_DATE`, `CALENDAR_MONTH`, `SOURCE_TIMESTAMP` | `EvidenceFact()` (not applicable) |

### Key empirically verified physical facts and invariants

1. **Stage vertical reference and unit (`m+NHN` → `m`):**
   - Live CSV headers (`"Wasserstand in m+NHN"`) and WaterML 2.0 XML (`<wml2:uom uom='m+NHN'/>`) publish water surface elevation in metres above Normalhöhennull (`NHN`), matching `de_pegelonline`'s `m+NN` convention: `source_unit = KNOWN("m+NHN")`, `normalized_unit = "m"`, `vertical_reference = KNOWN("above_sea_level")`, `vertical_datum = KNOWN("NHN")`.
   - WaterML XML (`smode=x`) is used for `stage_daily_mean` (`tw`) and `stage_monthly_mean` (`mw`) because CSV `tw`/`mw` stage rounds `m+NHN` to whole integer metres while XML preserves `0.01 m` precision. CSV (`smode=c`) is used for `stage_15min` (`ew`), where CSV already preserves `0.01 m` precision, is ~12× smaller than XML, and includes current-day intraday rows omitted by XML `ew`.

2. **15-minute `ew` statistic (`KNOWN("mean")`):**
   - Both Berlin's official CKAN metadata (`datenregister.berlin.de/api/3/action/package_show?id=wasserportal-berlin`: *"arithmetisches Mittel der Messwerte über das Zeitintervall von 15 Minuten"*) and WaterML 2.0 XML (`interpolationType` `ConstPrec` / *"Average in preceding interval"*) explicitly declare 15-minute values as arithmetic means.
   - All 3 `15min` products (`stage_15min`, `discharge_15min`, `water_temperature_15min`) therefore publish `statistic = KNOWN("mean")` (backed by `source.product.wasserportal_routes` and `source.product.series_meaning_witnesses`).

3. **Temporal facts (`time_zone`, `temporal_support`, `day_definition`, `timestamp_anchor`, `label_time`):**
   - Empirical multi-operator DST checks (`2025-03-30`, `2025-10-26`, `2026-03-29`, `2026-10-25` across Land Berlin `5870400`/`141` and WSV `582740`) show an unbroken 96-interval/day fixed-CET (`UTC+01:00`, no DST) wall clock on CSV `ew` (live readings up to `19:30` at `18:59 UTC`), with daily `tw` matching `00:00..23:45` wall clock in both winter and summer.
   - However, neither the portal nor `wasserportal_berlin_getting_data.pdf` states an explicit timezone label, WaterML XML stamps literal `+00:00` offsets onto the same CET wall-clock times, and `00:00..23:45` vs `00:15..24:00` interval anchoring differs by single boundary samples.
   - Following RivRetrieve's strict non-guessing contract (matching `de_bw`, `de_niwis`, `de_rlp`), `time_zone`, `temporal_support`, `day_definition`, `timestamp_anchor` remain `EvidenceState.SOURCE_SILENT`, `label_time` remains `None`, and runtime observations emit `time_zone="unknown"` while documenting the observed fixed-CET behavior and XML `+00:00` offset defect in research and Step 7 user docs.

4. **Missing-value sentinels (all 3 operators & all 3 granularities):**
   - **Discharge (`odf`/`wdf`) & water temperature (`owt`):** Mask only `-777` (e.g., `-777`, `-777,0`, `-777,00`, `-777,000`). Preserve genuine negative reverse-canal discharge (e.g., `-4.246 m³/s` at `5870400` *Alsenbrücke*).
   - **Stage (`ows`/`wws`, `tw`/`mw`/`ew`, CSV & XML):** Server adds station `Pegelnullpunkt (m +NHN)` to `-7.77 m` (from raw `-777 cm`), verified 1:1 on identical missing timestamps across Land Berlin (`5870400` `28.85 - 7.77 = 21.08` matching 134 `-777,000` timestamps in `odf_ew`; `5865300` `31.41 - 7.77 = 23.64`), WSV (`582720` `28.00 - 7.77 = 20.23` matching `-777,000` in `wdf_tw`; `582740` `27.99 - 7.77 = 20.22`), and Land MV (`5811000` `60.00 - 7.77 = 52.23`). Mask stage values equal to `-777.0` OR within `1e-6` of `round(pegelnullpunkt_m - 7.77, 2)` using each station's verified `elevation_m` from `station_metadata.parquet`.

5. **Duplicate summer DST rows on Land Berlin `tw`/`mw`:**
   - Land Berlin `ows`/`odf` `tw` and `ows` `mw` emit duplicate rows across summer DST windows (`2025-03-31`..`2025-10-26`, `2026-03-30`..`2026-10-25`; `T00:00:00+00:00` and `T01:00:00+00:00` in XML, repeated `Datum` / `Jahr;Monat` in CSV) with **zero** value discrepancies across 1,274 checked pairs.
   - Deduplicate duplicate calendar dates (`tw`) or months (`mw`) **only when all values for that date/month are identical**; if two rows for the same calendar date/month ever disagree in measurement value, fail closed with `UnsupportedSourceStructureError` (`source.unsupported_structure`).

6. **Mixed cadence on WSV `wdf` `sreihe=ew` (`PT15M` vs `P1D`):**
   - Live probing established that some WSV/Land MV `wdf` `ew` gauges emit genuine 15-minute (`900 s`) data (`580430` *Ketzin*, `5811000` *Bolt OP*), whereas others (`582720` *Berlin-Mühlendamm OP*, `582670` *Grosse Tränke Wehr UP*) emit daily (`86,400 s`, `00:00` only) values under `sreihe=ew`.
   - `discharge_15min` remains in the catalogue (`frequency="PT15M"`), and runtime parsing must inspect actual step spacing on `ew` responses: if a validly parsed `ew` response has daily (`86,400 s` / `00:00`-only) cadence rather than 15-minute (`900 s`) cadence, emit `OutcomeStatus.UNSUPPORTED` (never mislabel daily values as `PT15M`).

7. **Declared `AnnotationSchema` (`src/rivretrieve/_internal/providers/de_berlin/annotations.py`):**
   - Declare `DE_BERLIN_OBSERVATION_SCHEMA` (`schema_id="de_berlin.observation"`, `scope=AnnotationScope.OBSERVATION`) with plain Polars `String` field `occurrence_timestamp` preserving verbatim `Zeitpunkt Minimum` / `Zeitpunkt Maximum` strings (`"dd.mm.yyyy HH:MM"`, null on `-777` missing rows) for daily `owt` min/max and monthly `odf`/`wdf`/`owt` min/max products.
   - Reference URL: `https://wasserportal.berlin.de/download/wasserportal_berlin_getting_data.pdf` (official 2026 API/data guide).
   - Keep `ObservationResult.data` unchanged; do not create stream variants for annotation fields.

8. **Character encoding & upstream CSV header quirks:**
   - Decode both CSV (`smode=c`) and WaterML XML (`smode=x`) bytes strictly as `iso-8859-15` (ignoring the misleading `charset=utf-8` HTTP header and `encoding='UTF-8'` XML declaration) so German umlauts (`Gewässer`), `°C`, and `m³/s` never mojibake or fail decode.
   - Recognize the exact upstream water-temperature CSV header spelling `"Wasssertemperatur in °C"` (triple `s`).

## Deliverables and acceptance criteria

1. **Private Step 3 evidence (`RivRetrieve/verification-evidence`):**
   - Retain fresh manifest-bound collection `de_berlin-series-2026-12-31-v1` (via `archive intake` + `archive publish` + independent `archive fetch` SHA-256 parity check) containing representative CSV and WaterML XML witnesses across all 3 operators (`Land Berlin` `ows`/`odf`/`owt`/`owq`, `WSV` `wws`/`wdf`, `Land MV` `wws`/`wdf`), all 3 granularities (`tw`/`mw`/`ew`), summer DST duplicates, `PNP - 7.77` & `-777` sentinels, negative reverse discharge, `Zeitpunkt Minimum`/`Maximum`, DST transition days, and both 15-min (`580430`) and daily-only (`582720`) WSV `wdf` `ew` responses.
   - Register `de_berlin-series-2026-12-31-v1` in `inventory/collections.json`, wire `source.product.series_meaning_witnesses` in `declarations/de_berlin/catalogue.json` and `archive/test_bindings.py`, and extend `research/de-berlin-source-access.md` with the Step 3 section.
2. **Provider code & certified catalogue (`RivRetrieve/RivRetrieve` on `port/de-berlin`):**
   - Add `src/rivretrieve/_internal/providers/de_berlin/annotations.py` (`DE_BERLIN_OBSERVATION_SCHEMA`).
   - Update `src/rivretrieve/_internal/providers/de_berlin/series.py`, `origins.py`, and `generate_catalogue.py` with the settled `PhysicalFacts`, bespoke `ProductSpec` / `SourceSeries` builders paired with `reuse_known_series` (matching `de_bw`/`de_niwis`/`de_rlp` so `SOURCE_SILENT` temporal facts and `OutcomeStatus.UNSUPPORTED` daily-cadence `wdf` `ew` handling remain explicit), `SERIES_MEANING_EVIDENCE`, sentinel/cadence/deduplication helpers, and `annotations.py` declaration registration.
   - Rebuild and commit the updated Format v4 catalogue (`src/rivretrieve/_internal/providers/de_berlin/catalogue/`) via controlled `verify.py --catalogue-inputs` against the merged `verification-evidence` SHA.
   - Add focused unit tests (`tests/test_de_berlin_series.py` + updates to `tests/test_de_berlin_catalogue.py`) covering `PhysicalFacts`, `vertical_reference`/`vertical_datum`, `ew` `statistic="mean"`, `DE_BERLIN_OBSERVATION_SCHEMA`, stage sentinel (`PNP - 7.77`) vs `-777` vs genuine negative discharge, lossless summer-DST deduplication + fail-closed value conflict, ISO-8859-15 decoding, and daily-cadence `wdf` `ew` detection.
3. **Verification:**
   - Controlled `verify.py --catalogue-inputs` passes (`test_catalogue_origin_certification.py` + `test_catalogue_descriptor.py -k de_berlin` + `private-source-tests`).
   - Targeted offline tests (`test_de_berlin_series.py`, `test_de_berlin_catalogue.py`, `test_catalogue_descriptor.py`, `test_catalogue_evidence.py`, `test_catalogue_lazy_pushdown.py`, `test_frequency.py`, `test_package.py`, `test_provider_service_policies.py`, `test_station_metadata_areas.py`), `docs/scripts/metadata_fields.py --check`, `ruff check`, `ruff format --check`, and `ty check src/rivretrieve/_internal/providers/de_berlin` all pass.
   - Zero shared-engine `src/` changes on `port/de-berlin`.
