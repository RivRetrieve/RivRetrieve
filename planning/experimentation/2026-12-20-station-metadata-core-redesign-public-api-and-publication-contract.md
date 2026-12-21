# Station Metadata v4 Layout Benchmark and Pilot Spike

- **Vision:** [2026-12-20-station-metadata-core-redesign-public-api-and-publication-contract.md](../visions/2026-12-20-station-metadata-core-redesign-public-api-and-publication-contract.md)
- **Associated issue:** [RivRetrieve/RivRetrieve#1424](https://github.com/RivRetrieve/RivRetrieve/issues/1424)

## Question 1 — Physical on-disk v4 layout and field catalog storage

Compare three v4 Parquet layouts and three field-catalog mechanisms across all 31 built-in providers (converted in a temporary directory without altering committed catalogues):

- **Candidate A:** `stations.parquet` unchanged (5 columns) + single wide `station_metadata.parquet` (7 non-geometry core columns + `in_extra=True` native columns + optional `source_scopes`) + `metadata_fields.json`.
- **Candidate B:** `stations.parquet` unchanged + `station_metadata_core.parquet` + optional `station_metadata_extra.parquet` + `metadata_fields.json`.
- **Candidate C:** Merge 5 non-geometry core columns into `stations.parquet` (10 columns) + optional `station_metadata_extra.parquet` + `metadata_fields.json`.
- **Field catalog:** `metadata_fields.json` vs `metadata_fields.parquet` vs Parquet footer `schema_metadata`.

## Observations (cold subprocess, median of 5 runs, `main` at `a1b758d8`)

### Combined disk size (31 built-in providers, `stations.parquet` + metadata + field catalog)

| Layout | Bytes | vs v3 baseline |
| --- | ---: | ---: |
| v3 baseline (`station_metadata.parquet` 2,789,361 B + `stations.parquet` 1,515,211 B) | 4,304,572 | baseline |
| Candidate A (single wide + JSON) | 2,532,693 | -41.2% |
| Candidate B (split core + extra + JSON) | 2,760,614 | -35.9% |
| Candidate C (merged stations + extra + JSON) | 2,462,407 | -42.8% |

Field catalog alone across 31 providers: `metadata_fields.json` = `39,490 B`; `metadata_fields.parquet` = `158,841 B`.

### Latency, delta peak RSS, and provenance isolation

| Workload | Wall (ms) | Delta RSS (MB) | `provenance*` opens |
| --- | ---: | ---: | ---: |
| v3 single station core (`usgs_nwis` `07374000`) | 5.93 | 31.50 | 0 |
| A single station core (`usgs_nwis` `07374000`) | 3.64 | 24.30 | 0 |
| B single station core (`usgs_nwis` `07374000`) | 3.66 | 23.70 | 0 |
| C single station core (`usgs_nwis` `07374000`) | 2.86 | 22.84 | 0 |
| A single station `extra=True` (`usgs_nwis` `07374000`) | 3.98 | 24.84 | 0 |
| B single station `extra=True` (`usgs_nwis` `07374000`) | 4.74 | 25.58 | 0 |
| C single station `extra=True` (`usgs_nwis` `07374000`) | 3.98 | 24.88 | 0 |
| A all 31 core | 19.61 | 43.27 | 0 |
| B all 31 core | 19.39 | 41.91 | 0 |
| C all 31 core | 12.49 | 38.69 | 0 |
| A `find(station='07374000')` scan 31 `stations.parquet` | 10.55 | 27.38 | 0 |
| C `find(station='07374000')` scan 31 `stations.parquet` | 11.02 | 27.58 | 0 |
| `metadata_fields()` JSON (31 providers) | 0.70 | 0.12 | 0 |
| `metadata_fields()` Parquet (31 providers) | 9.30 | 24.41 | 0 |
| `metadata_fields()` footer (31 providers) | 0.91 | 1.19 | 0 |
| `metadata_fields('usgs_nwis')` JSON | 0.06 | 0.02 | 0 |
| `metadata_fields('usgs_nwis')` Parquet | 1.71 | 17.17 | 0 |
| `metadata_fields('usgs_nwis')` footer | 0.15 | 0.83 | 0 |

### Croissant validation (`mlcroissant` + `rdflib`)

Using the repository's existing JSON-LD `@context`, a Parquet table containing `String`, `Date`, naive microsecond `Datetime`, `List(String)`, `List(Integer)`, `List(Float64)`, `List(Boolean)`, `List(Date)`, and `List(Datetime)` columns loaded and iterated cleanly via `mlcroissant.Dataset.records("station_metadata")` and parsed cleanly into 101 RDF triples in `rdflib` (905.9 ms including full dataset validation and record iteration). `null` and `[]` list cells remained distinct.

## Limitations

- The layout conversion mapped v3 `station_metadata.parquet` rows only; `#1428`–`#1431` will add additional provider-specific native columns, which will increase wide-table sizes somewhat.
- Candidate A reads `station_metadata.parquet` with Polars column projection for `extra=False`, which avoids joining an extra file when `extra=True`.

## Decision

Adopt **Candidate A** (single wide `station_metadata.parquet` + sidecar `metadata_fields.json`, keeping `stations.parquet` unchanged at 5 columns):

- 41.2% smaller combined disk size than v3, avoiding breaking `STATION_CATALOG_SCHEMA` and keeping `find()` slightly faster than Candidate C.
- Smaller and faster on `extra=True` than Candidate B (no second Parquet open or join).
- `metadata_fields.json` is 4x smaller, 13x faster, and 200x lower delta RSS than Parquet for 31-provider `rr.metadata_fields()`, and avoids Parquet footer metadata coupling.

## Question 2 — End-to-end v4 pilot ergonomics spike

Exercised the full v4 pipeline (`StationMetadataField` -> `build_station_metadata_v4` / `merge_scoped_station_metadata` -> `build_catalogue_metadata` -> `load_packaged_catalogue_artifact` -> `mlcroissant.Dataset` + `rdflib.Graph` -> `rr.metadata` / `rr.metadata_by_provider` / `rr.metadata_fields`) across three pilot catalogues in `tests/test_station_metadata_v4.py`:

- `pilot_a`: `uk_nrfa` lossless 1:1 deduplication + `Date` + naive `Datetime("us")` + `uk_ea`-style `List(String)` + `usgs_nwis` `sq mi`/`feet` conversions and padded `alt_va` + declarative inline-unit/decimal-comma parsing + unknown-unit preservation.
- `pilot_b`: `fr_hubeau`/`at_ehyd`-style multi-scope merge with conflicting names, `<scope>.<field>` collision qualification, `Int64` datum code cast to `elevation_datum: String` (`in_extra=True`), and `source_scopes: List(String)`.
- `pilot_empty`: zero-field provider (`metadata_fields=()`).

## Takeaways

- All three v4 pilot catalogues passed `mlcroissant.Dataset.records("station_metadata")` and `rdflib.Graph` parsing, including list-valued `subjectOf` locators on multi-scope core columns and `metadata_fields.json` as a `cr:FileObject` distribution entry.
- Caught and fixed two runtime bugs before cutover: `Sequence` in `src/rivretrieve/_internal/discovery.py` was only imported under `TYPE_CHECKING`, and projected `extra=[...]` validation failed when callers requested columns in a different order than catalog order.
- Confirmed zero `provenance*` file opens (via `sys.addaudithook`) and zero newly imported observation fetch/parse or bulk-store modules during `rr.metadata`, `rr.metadata_by_provider`, and `rr.metadata_fields`.
