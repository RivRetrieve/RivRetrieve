# `es_cedex` User Documentation

Associated issue: [RivRetrieve/RivRetrieve#1457](https://github.com/RivRetrieve/RivRetrieve/issues/1457) (Program [RivRetrieve/RivRetrieve#341](https://github.com/RivRetrieve/RivRetrieve/issues/341)).

Implementing this vision completes issue `#1457` once the complete provider guide, navigation/index/README/coverage-map updates, and documentation contract tests are merged into `RivRetrieve/RivRetrieve` (`port/es-cedex`), verified on `port/es-cedex`, and `#1457` is reconciled. Program `#341` remains `OPEN`, tracker `#870` remains `- [ ] 🚧`, and Step 8 (`#1458`, manual final review stop gate) remains open.

## Goal and Context

Steps 1–6 (`#1451`–`#1456`) implemented and verified the Spain MITECO & CEDEX *Anuario de Aforos* (`es_cedex`) lazy revision-12 `BulkStore` provider on `port/es-cedex` (HEAD `8bb4c035` after PR `#1513`, with companion evidence on `RivRetrieve/verification-evidence` `main` `4322b322` after PR `#281`).

Currently, [`docs/providers/es_cedex.md`](../../docs/providers/es_cedex.md) is still a 23-line Step 2 catalogue-only stub, `docs/README.md`, `mkdocs.yml`, `docs/usage.md`, `docs/station-metadata.md` (`## Data rights`), `docs/scripts/coverage_map.py`, `docs/assets/coverage-map.png`, and `README.md` do not yet list `es_cedex` as an implemented observation provider, and `tests/test_coverage_map.py::test_catalogue_counts_match_readme_and_observation_capabilities` fails on `port/es-cedex` because `es_cedex` is observation-capable (`BulkStore`) but not yet listed in `PROVIDER_COUNTRY` or `README.md`.

Step 7 delivers complete, verified, user-facing documentation for `es_cedex` following [`docs/AGENTS.md`](../../docs/AGENTS.md) and [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#7-user-documentation).

## Repository Facts Learned During Discovery

- **Already updated on `port/es-cedex`:** `docs/_generated/reference-tables.md` (bulk store row), `docs/request-policies.md` (table row + bulk transport prose), and the provider table row in `docs/station-metadata.md` already include `es_cedex`.
- **Existing bulk-provider exemplars:** [`docs/providers/cl_dga.md`](../../docs/providers/cl_dga.md) and [`docs/providers/pl_imgw.md`](../../docs/providers/pl_imgw.md) establish the shared bulk-provider section structure and tone; [`tests/test_cl_dga_documentation.py`](../../tests/test_cl_dga_documentation.py) establishes the offline and retained-evidence documentation test pattern.
- **Exact `README.md` / `test_coverage_map.py` count contract:** `tests/test_coverage_map.py::test_catalogue_counts_match_readme_and_observation_capabilities` asserts that `README.md`'s provider table count equals `rr.as_frame(rr.find()).select("provider_id", "station_id").unique()` per observation-capable provider. For `es_cedex`, `stations.parquet` retains `1,508` river station identities, of which **`1,479`** have at least one selectable series (`1,428` `caudal`, `1,404` `altura`, `1,353` both, `51` stage-only, `75` discharge-only, `29` with zero `afliq.csv` rows). Therefore `README.md`'s table must list **`1,479`** alongside an explanatory note below the table (mirroring `at_ehyd`, `pe_senamhi`, and `si_arso`) stating that the packaged catalogue retains `1,508` river station identities, of which `1,479` have selectable series in this snapshot.
- **Verified `es_cedex` facts (from Steps 1–6):**
  - Published by *Ministerio para la Transición Ecológica y el Reto Demográfico* (MITECO) and *Centro de Estudios Hidrográficos* (CEH) del CEDEX (*Anuario de Aforos*), compiling 9 *Confederaciones Hidrográficas* (`Cantábrico`, `Duero`, `Ebro`, `Guadalquivir`, `Guadiana`, `Júcar`, `Miño-Sil`, `Segura`, `Tajo`) plus *Augas de Galicia* (`Galicia Costa`).
  - Excludes Catalonia internal basins (Agència Catalana de l'Aigua, `es_aca`, `#542`), Andalusia Mediterranean/Atlantic internal basins, Basque internal basins, Balearic Islands, and Canary Islands, as well as real-time SAIH telemetry, reservoir/canal tables (`afres`, `afcan`), and monthly/annual summaries.
  - 20 per-basin semicolon-delimited ISO-8859-1 CSVs (`10` `estaf.csv` + `10` `afliq.csv`, `~460.7 MB` total in edition `2021-2022`), compiling to `~153.5 MB` (`160,915,401` B, `34,963,180` rows across `1912-01-01` to `2022-09-30`), `~1.09 GB` peak transient disk footprint with a `2.5 GB` (`ES_CEDEX_REQUIRED_FREE_BYTES`) preflight check, and `~3–4` minutes compile wall time on the verification machine.
  - `ceh.cedex.es` requires TLSv1.2 static RSA (`AES256-GCM-SHA384`), handled automatically via host-scoped `tls_ciphers` on `es_cedex.cedex_portal`.
  - Daily products: `discharge` (`caudal` in `afliq.csv`, Daily, Mean, `m³/s` → `m³/s`) and `stage` (`altura` in `afliq.csv`, Daily, Mean, `m` → `m`). Both `frequency = "P1D"` and `statistic = "mean"` are `KNOWN` (`Descripción_Tablas_Mto.pdf`).
  - Unestablished (`SOURCE_SILENT` / `unknown`) physical facts: `temporal_support`, `day_definition`, `timestamp_anchor`, `time_zone` (naive dates `YYYY-MM-DDT00:00:00.000000` with `time_zone="unknown"`; `rr.to_utc` refuses conversion), and for `altura`, `vertical_reference` and `vertical_datum`. Notably, `31` stations explicitly state `OBTENCION DE DATOS DIARIOS SEGUN DIA HIDROLOGICO (8 A 8)` in `estaf.csv` `comentario`, confirming mixed daily accumulation boundaries.
  - Values & absence: `0.0` values are genuine measurements (`722,760` discharge zeros, `462,187` stage zeros); negative stage values (`48,881` rows down to `-10.0 m`) are legitimate below-datum readings, not sentinels; published empty CSV cells (`""`) emit present rows with `value = None` (`null` in `result.data`, preserved as `published_blank` in optional `receipts=True` Parquet excerpts); absent calendar dates emit no row.
  - Series-level annotations (`es_cedex.series`, `AnnotationScope.SERIES`): exposed via `rr.series(result, annotations=True)` (joining fields onto series rows) and `rr.annotations(result, schema="es_cedex.series")` (direct table), with `anuario_edition` (e.g. `"2021-2022"`), `observ1` (station observation/revision notes, `543` stations), and `comentario` (station remarks including `8 A 8` hydrological-day notes, `597` stations). Calling `rr.annotations(result)` lists these 3 `scope="series"` fields; observation-scope annotations are absent (`scope == "observation"` has zero rows and `result.to_polars(annotations=True)` adds no observation-level columns).
  - `status.source_vintage` and `result.provenance.source_vintage` remain `None` (no published release date; edition identifier is carried in `anuario_edition`).
  - Station coordinates are projected offline from `xetrs89`/`yetrs89` (`EPSG:25830` → `EPSG:4326`), avoiding upstream errors in `longwgs84`/`latwgs84`. Station metadata exposes `lugar` (station name), `corriente` (water-body name), `suprest` (station drainage area, `km²`), `alti` (elevation, `m`, vertical datum unknown; `0.0 m` coastal gauge preserved), plus `gr_cuenca`, `munombre`, `prov_nombre`, `serv`, `cod_saih`, `suprcnc`, `altimax`, `comentario`, and `observ1` via `extra=True`.
  - Terms & citation: `result.provenance.license` is `None` (so fetches emit `('info', 'provenance.license_not_established')`), while `result.provenance.citation` is populated verbatim with `"Fuente: «© Ministerio para la Transición Ecológica y el Reto Demográfico»"` (from MITECO IDE *Anuario de Aforos*, authorizing free reuse with attribution under Ley 37/2007 RISP). MITECO/CEDEX pages also carry provisional / `"datos sólamente informativos"` disclaimers, and CEH–CEDEX's site-wide *Aviso Legal* states general website restrictions.

## Settled Decisions and Deliverables

### 1. Complete Provider Page (`docs/providers/es_cedex.md`)

Replace the Step 2 stub with the full user-facing provider guide following `docs/AGENTS.md` (factual explanatory voice, **zero em dashes** `\u2014`, no rhetorical contrastive negation, exact public API names, no internal verification mechanics or internal identifiers such as `product_id`/`caudal`/`altura` as API filter names or `result.outcomes`) and `docs/maintenance/provider-ports.md#7-user-documentation`:

- **Opening summary table:** Mirror `docs/providers/cl_dga.md` / `pl_imgw.md` rows verbatim, placing `Request policy` directly after `Credentials` (concise publisher rate-limit/TLS note + `rr.policy("es_cedex")` + link to `[Policies by provider](../request-policies.md#policies-by-provider)`, without repeating RivRetrieve operating-recommendation defaults like interval seconds, concurrency, or chunk size).
- **Worked examples (exact verified output against the 2021–2022 archive):**
  1. Archive preparation snippet (`import rivretrieve as rr` / `rr.download("es_cedex")`) warning that it downloads and compiles all 20 per-basin CSVs (~461 MB download, ~153.5 MB compiled store, ~3–4 min, `2.5 GB` free-space preflight check).
  2. Multi-product 1-week retrieval example on a major active river gauge (retrieving both daily discharge in `m³/s` and daily stage in `m`), printing a clean preview (`time`, `time_zone`, `value`, `unit`, or `quantity` alongside `value`/`unit`), row count, and `result.issues` showing `[('info', 'provenance.license_not_established')]`. State clearly that a single example week does not guarantee continuous records or national coverage, and state the honest verification basis (verified against the 2021–2022 archive snapshot).
  3. Compact `rr.cache_status("es_cedex")` snippet showing `present` and `source_vintage = None`.
  4. Compact `rr.series(result, annotations=True)` snippet showing `anuario_edition`, `observ1`, and `comentario` (on either the same gauge or a station with non-null notes so users see real series-annotation output).
- **Required sections & content:**
  - `## Who measures, and who publishes` (MITECO & CEH–CEDEX, 10 demarcations, explicit exclusion of Catalonia internal basins `es_aca` and other regional/insular networks, exclusion of SAIH telemetry / reservoir / canal / monthly-annual tables).
  - `## Downloading the archive` (20 CSVs, ~461 MB / ~153.5 MB / ~1.1 GB peak working space / `2.5 GB` preflight, automatic `ceh.cedex.es` TLS handling, `RIVRETRIEVE_CACHE_DIR`, `source_vintage = None`, `cache="bypass"`/`"reuse"` local reads, `cache="refresh"` refusal, atomic replacement and failed-refresh preservation).
  - `## What you can retrieve` with the exact verbatim header:
    ```markdown
    | Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
    ```
    covering `discharge` (`caudal` in `afliq.csv`, Daily, Mean, `m³/s`, `m³/s`) and `stage` (`altura` in `afliq.csv`, Daily, Mean, `m`, `m`), catalogue counts (`1,508` stations; `1,479` with selectable series; `1,428` discharge, `1,404` stage, `1,353` both, `51` stage-only, `75` discharge-only, `29` empty; `1912-01-01` to `2022-09-30` snapshot span), station metadata (`lugar`, `corriente`, `suprest`, `alti`, plus `extra=True`), and `EPSG:25830` → `EPSG:4326` coordinate projection from `xetrs89`/`yetrs89`.
  - `## Time, values, and series annotations` (or `## Time and data status`): naive daily timestamps with `time_zone="unknown"` and `rr.to_utc` refusal; unestablished daily boundary / vertical datum and the 31 `8 A 8` hydrological-day stations; `0.0` vs negative stage vs published blanks (`null` in `result.data`, `published_blank` in optional `receipts=True` excerpts) vs omitted absent dates; `rr.series(result, annotations=True)` and `rr.annotations(result)` (`scope="series"`, `es_cedex.series`) while observation-scope annotations are absent (`result.to_polars(annotations=True)` adds no observation columns).
  - `## Terms and citation`: verbatim MITECO Spanish reuse clause + unofficial English translation; `result.provenance.license = None` (`provenance.license_not_established`, MIT covers software only) vs populated verbatim `result.provenance.citation`; explicit MITECO/CEDEX `"datos sólamente informativos"` / provisional caveat and CEH–CEDEX site-wide *Aviso Legal* caveat; clearly labeled **Suggested citation**.
  - `## Sources`: verified official publisher URLs and link to the private verification archive.

### 2. Navigation, Cross-Links, `README.md`, and Coverage Map

- **`docs/README.md`:** Add `- [Spain: MITECO & CEDEX (Anuario de Aforos)](providers/es_cedex.md)` in alphabetical order under `## Providers`.
- **`mkdocs.yml`:** Add `- Spain (MITECO & CEDEX): providers/es_cedex.md` in alphabetical order under `Providers:`.
- **`docs/usage.md`:** Update the bulk-download provider list (line 481) to include Spain (`es_cedex`).
- **`docs/station-metadata.md`:** Add a MITECO/CEDEX bullet under `## Data rights` linking to `providers/es_cedex.md#terms-and-citation` (summarizing free reuse with attribution, `license = None`, and informative/provisional caveats).
- **`docs/scripts/coverage_map.py` and `docs/assets/coverage-map.png`:** Add `"es_cedex": "ESP"` to `PROVIDER_COUNTRY`, remove `"ESP": "Spain"` from `PLANNED_COUNTRY`, and regenerate `docs/assets/coverage-map.png` so Spain renders as implemented green (passing a cached Natural Earth ZIP if offline or fetching the public Natural Earth 1:50m ZIP).
- **`README.md`:**
  - Update `"from thirty-one different providers in twenty-eight countries"` → `"from thirty-two different providers in twenty-nine countries"`.
  - Add `| Spain | MITECO & CEDEX (Anuario de Aforos) | \`es_cedex\` | 1,479 | Bulk download |` in alphabetical order under `Providers and access`.
  - Add the explanatory note below the table (using absolute `https://rivretrieve.github.io/providers/es_cedex/` URL per `test_readme_links_work_outside_the_repository`): Spain's `es_cedex` catalogue retains 1,508 river station identities; 1,479 have selectable series in this snapshot.
  - Remove `Spain` from `Countries coming soon`.

### 3. Documentation Contract Tests (`tests/test_es_cedex_documentation.py`)

Add `tests/test_es_cedex_documentation.py` (following `tests/test_cl_dga_documentation.py`):

- Offline assertions (`--logic-only`):
  - Zero em dashes (`\u2014`) in `docs/providers/es_cedex.md` and zero leaked internal tokens (`product="`, `product_id`, `result.outcomes`).
  - Valid Python syntax across all code blocks (`compile`/`ast.parse`), exact presence of `rr.download("es_cedex")`, verbatim `"What you can retrieve"` table header, and exact table-to-catalogue parity (`quantity`, `published_id`, `frequency`, `statistic`, `unit`).
  - `docs/providers/es_cedex.md` linked from `docs/README.md`, `mkdocs.yml`, `docs/usage.md`, `docs/station-metadata.md`, and `README.md`.
- Exact example-output verification:
  - Verify the documented example snippets reproduce their exact `Output:` blocks against a compiled local store (using a small self-contained synthetic/real-value fixture in `--logic-only` mode, or compiling exact documented rows from the 2021–2022 archive) with zero network access (`socket.socket.connect` denied).

## Scope Boundaries and Constraints

- **Target branch:** `port/es-cedex` (never `main`) in `RivRetrieve/RivRetrieve`.
- **No runtime or catalogue mutations:** Do not modify any files under `src/` or packaged `catalogue/`.
- **Prose rules (`docs/AGENTS.md`):** Zero em dashes (`\u2014`), factual voice, no rhetorical contrastive negation, exact public API names, and no private verification mechanics or local filesystem paths.
- **Honest verification basis:** Do not claim that the worked example was run via live network download on `2026-12-21` if live `ceh.cedex.es` DNSSEC `SERVFAIL` still prevents live download; state the actual verified archive snapshot basis accurately.
- **Explicit exclusions:** Do not start Step 8 `main` alignment or final manual review (`#1458`), do not close Program `#341`, and do not tick `- [x]` in tracker `#870` (update `#870` status note to Steps 1–7 complete / next Step 8 `#1458` only after `#1457` closes).

## Evidence of Success

- `docs/providers/es_cedex.md`, `docs/README.md`, `mkdocs.yml`, `docs/usage.md`, `docs/station-metadata.md`, `docs/scripts/coverage_map.py`, `docs/assets/coverage-map.png`, `README.md`, and `tests/test_es_cedex_documentation.py` are merged into `port/es-cedex`.
- All documentation, coverage-map, reference, and lint checks pass on `port/es-cedex`:
  - `tests/test_es_cedex_documentation.py`
  - `tests/test_documentation.py`
  - `tests/test_documentation_examples.py`
  - `tests/test_coverage_map.py` (all tests passing, including `test_catalogue_counts_match_readme_and_observation_capabilities`)
  - `tests/test_supporting_documentation.py`
  - `tests/test_reference_contracts.py`
  - `ruff check src tests`
  - `mkdocs build --strict` (if `mkdocs` is installed in the environment; otherwise report clearly)
- Independent review returns `APPROVE` with no unresolved defects.
- `#1457` is closed as `COMPLETED` with a safe public handoff summary pointing to Step 8 (`#1458`).

## Known Risks and Open Implementation Details

- **Regenerating `docs/assets/coverage-map.png`:** Requires fetching the public Natural Earth 1:50m boundaries ZIP (`https://naturalearth.s3.amazonaws.com/50m_cultural/ne_50m_admin_0_countries.zip`) outside the sandbox (or passing `--world` with a local copy). Confirm Spain renders in implemented green and no other country regresses.
- **Binary merge conflict before Step 8:** If another provider port merges to `main` before Step 8, `docs/assets/coverage-map.png` will be regenerated cleanly during Step 8 `main` alignment.
- **Reversible choices left to implementation:** Exact active station and 1-week date window for the opening multi-product example (so long as both `caudal` and `altura` are non-null, output is exact, and `rr.series(result, annotations=True)` shows real `es_cedex.series` fields cleanly).
