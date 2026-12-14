# Verify Poland Provider (`pl_imgw`) Against CAMELS-PL

Associated issue: [RivRetrieve/RivRetrieve#1238](https://github.com/RivRetrieve/RivRetrieve/issues/1238)

Implementing this vision completes issue #1238 once the 10 comparison hydrographs have been reviewed by the maintainer, the evidence record is retained in `RivRetrieve/verification-evidence`, and any uncovered defects are either resolved or tracked separately.

## Goal and Context

`pl_imgw` is an implemented bulk provider on `main` ([`docs/providers/pl_imgw.md`](../../docs/providers/pl_imgw.md), [`src/rivretrieve/_internal/providers/pl_imgw/`](../../src/rivretrieve/_internal/providers/pl_imgw/)) that downloads and compiles IMGW-PIB's national daily hydrological archive (`codz`, hydrological years 1951–2025) for daily discharge (`COPRZP`, m³/s), stage (`COSTAN`, cm converted to m), and water temperature (`COPTMP`, °C).

**CAMELS-PL** (Brzezińska et al., *Earth System Science Data Discussions*, [`essd-2026-821`](https://essd.copernicus.org/preprints/essd-2026-821/), covering 869 Polish catchments) has now been published. Following the Step 6 verification guidance in [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#6-verification), this work performs a bounded hydrological sanity check of `pl_imgw`'s public retrieval output against CAMELS-PL and presents 10 comparison hydrographs for maintainer inspection and feedback.

## Repository and Process Facts

- **Provider implementation:** `pl_imgw` is a `BulkStore` provider. Retrieval reads a locally compiled store populated by `rr.download("pl_imgw")`. Per `docs/providers/pl_imgw.md`, the archive (~867 files, ~122 MB download, ~223 MB compiled store) briefly required ~9 GB of temporary working space and ~85 minutes to download and compile on the previous verification machine.
- **No pre-existing local data:** Neither CAMELS-PL nor a compiled `pl_imgw` store is currently present on the maintainer's machine.
- **Evidence conventions:** Follow [`docs/maintenance/provider-ports.md`](../../docs/maintenance/provider-ports.md#6-verification) and [`docs/maintenance/evidence.md`](../../docs/maintenance/evidence.md). Existing CAMELS cross-checks in the private `RivRetrieve/verification-evidence` repository—specifically `research/fi-syke-camels-comparison.md` and `research/dk-vanda-camels-dk-comparison.md` (with figures under `research/assets/`)—establish the expected format and level of detail.

## Settled Decisions and Constraints

1. **External data acquisition:**
   - Download CAMELS-PL from its official data repository cited in `essd-2026-821` (confirming the exact Zenodo DOI/version—e.g. `10.5281/zenodo.24725254`—directly from the preprint) into a local directory outside both `RivRetrieve` and `verification-evidence`.
   - Run a fresh `rr.download("pl_imgw")` into a local cache directory outside both repositories (via `RIVRETRIEVE_CACHE_DIR` or equivalent), ensuring adequate temporary disk space (>= 9 GB free).
2. **Station matching and reproducible sampling:**
   - Match CAMELS-PL catchments confidently to `pl_imgw` catalogue stations (using exact IMGW-PIB station IDs if CAMELS-PL publishes them, corroborated with coordinates/drainage area where available; otherwise explicit coordinate/area matching with clear thresholds).
   - Draw a reproducible random sample (fixed seed, never selected for agreement) of **10 matched gauges** that each have actual overlapping numeric daily discharge observations (`n > 0` aligned non-null pairs) in the comparison window.
   - Any sampled station that returns no observations or has zero overlapping non-null pairs must be reported separately as unavailable or non-overlapping rather than counted toward the 10 compared gauges.
3. **Public API retrieval and honest comparison:**
   - Retrieve `pl_imgw` discharge strictly through RivRetrieve's public API (`rr.find` / `rr.fetch`), not by reading compiled store files directly.
   - Compare aligned daily observations with explicit unit conversion (if needed) and preserved gaps. Never filter, shift, or fit values to force agreement.
   - Investigate any meaningful discrepancies (distinguishing parser/unit/date bugs from genuine IMGW-PIB historical revisions or publication-cutoff differences).
   - Check historical reach near earliest-available coverage for at least one long-running station per `docs/maintenance/provider-ports.md`, rather than only probing a modern window.
4. **Visual inspection gate:**
   - Plot **10 hydrographs** (one per compared gauge) showing both RivRetrieve (`pl_imgw`) and CAMELS-PL with clear units and preserved gaps, and present them to the maintainer for visual inspection and feedback.
5. **Storage, disclosure, and scope boundaries:**
   - Retain the comparison report (`research/pl-imgw-camels-pl-comparison.md`, cross-linked with the existing `research/pl-imgw-source-access.md` record) and figure asset(s) (`research/assets/...`) in the private `RivRetrieve/verification-evidence` repository, recording CAMELS-PL version/DOI, `pl_imgw` archive download date and published coverage, tested RivRetrieve commit SHA, station matching, seed and sample, date window, unit handling, findings, historical-reach check, and limitations.
   - Never commit CAMELS-PL dataset files, compiled `pl_imgw` stores, or private source material to either `RivRetrieve` or `verification-evidence`.
   - Do **not** modify `RivRetrieve` library code or `docs/providers/pl_imgw.md` unless the comparison uncovers a genuine defect or documentation inaccuracy. If a defect is found, surface it clearly alongside the hydrographs rather than silently patching or hiding it.
   - Do **not** promote any `unknown` or `not_established` `pl_imgw` metadata/semantics (such as daily statistic, time zone, or vertical datum) to `known` on the basis of numeric agreement.

## Evidence of Success

- 10 hydrographs comparing `pl_imgw` (via RivRetrieve's public API) against CAMELS-PL are generated and presented to the maintainer for feedback.
- All 10 counted gauges have verified station identity matches and `n > 0` overlapping non-null daily discharge pairs; any excluded/non-overlapping sampled gauges are reported separately.
- Historical reach for at least one long-running station is checked and recorded.
- The comparison write-up and figure(s) are retained in `RivRetrieve/verification-evidence` following the existing `research/*-camels-*.md` pattern, with no raw CAMELS-PL data committed.
- A safe, concise summary is posted on issue #1238 once maintainer feedback is incorporated (closing #1238 if clean, or linking follow-up defect issues if discrepancies require fixes).

## Known Risks and Open Implementation Details

- **Download/compilation footprint:** A fresh `rr.download("pl_imgw")` requires substantial time and ~9 GB peak temporary disk space.
- **CAMELS-PL schema and units:** The implementing agent must verify the exact Zenodo version, file layout, station ID format, discharge column/units, and temporal coverage directly from the downloaded CAMELS-PL release and preprint.
- **Source revision drift:** IMGW-PIB revises and withdraws archived values (`lista_zmian_hydro.txt`); differences between a fresh IMGW-PIB download and the frozen CAMELS-PL snapshot may reflect source revisions rather than RivRetrieve bugs and should be diagnosed before attributing cause.
- **Reversible choices left to implementation:** Exact random seed, comparison window choice (e.g. a recent overlapping year/quarter near CAMELS-PL's end date, plus the historical-reach check), and figure layout (single 10-panel figure or individual panels) so long as all 10 hydrographs are clear and easy for the maintainer to inspect.
