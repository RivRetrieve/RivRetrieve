# Iceland IMO (`is_imo`) — Step 7: User Documentation

- **Effort issue:** [RivRetrieve/RivRetrieve#1394](https://github.com/RivRetrieve/RivRetrieve/issues/1394) (this vision completes `#1394` once delivered and verified on `port/is-imo`)
- **Program:** [RivRetrieve/RivRetrieve#1299](https://github.com/RivRetrieve/RivRetrieve/issues/1299) (`port/is-imo`, tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Target branch:** `port/is-imo` (**never `main`**)
- **Baseline:** `port/is-imo` at `6034eaa2` (Steps 1–6 `#1388`–`#1393` merged and closed; `RivRetrieve/verification-evidence` `main` at `295758c`)
- **Guide references:** [Step 7: User documentation](../../docs/maintenance/provider-ports.md#7-user-documentation) and [Documentation guidelines](../../docs/AGENTS.md)

---

## 1. Objective and Why It Matters

Steps 1–6 delivered the full Icelandic Meteorological Office (*Veðurstofa Íslands*, `is_imo`) integration, packaged 67-station catalogue, 11 admitted discharge/stage/water-temperature products, `is_imo.quality` observation annotations, and controlled `verify.py` + E-STREAMS verification. However, `docs/providers/is_imo.md` is still a 24-line port-in-progress placeholder, `is_imo` is not yet wired into `docs/README.md`, `mkdocs.yml`, or the terms list in `docs/station-metadata.md`, and `docs/assets/coverage-map.png` still renders Iceland grey.

Step 7 turns `is_imo` into a finished, user-ready provider page and documentation set on `port/is-imo` that accurately communicates what users can retrieve, how stream variants and units behave, how to read `is_imo.quality` annotations (including unmeasured `NaN` slots), what limitations and unknowns remain, and how to attribute IMO under `CC BY 4.0`.

---

## 2. Settled Decisions and Scope

### 2.1 Complete Provider Page (`docs/providers/is_imo.md`)

Replace the 24-line placeholder with a full English provider guide matching the shared section structure of existing provider pages (specifically [be_wal.md](../../docs/providers/be_wal.md) for KISTERS WISKI mixed-cadence `Unknown` frequency/statistic and observation annotations) and strictly following [docs/AGENTS.md](../../docs/AGENTS.md):

- **Prose and style constraints (strictly enforced):**
  - Factual, practical hydrologist voice; describe user-facing behavior and practical consequences rather than internal verification mechanics, receipt internals, or catalogue-counting procedures.
  - **Zero em dashes** (`—`) anywhere in `docs/providers/is_imo.md` (use sentence breaks, commas, parentheses, or explicit connecting words).
  - **Zero rhetorical contrastive negation** (`not merely X, but Y`).
  - Do **not** repeat RivRetrieve's operating-recommendation defaults (`minimum_interval_seconds=0.25`, `max_in_flight=2`, chunk sizes, or generic quota-wait mechanics) in body prose; link to `../request-policies.md` and `rr.policy("is_imo")` instead.
- **Opening summary table:**
  - Remove the "Port in progress" banner completely.
  - Keep the shared summary rows in order: `Provider`, `Country`, `Published by`, `Read from`, `Quantities`, `Stations in the catalogue`, `Station metadata`, `Credentials`, `Request policy` (directly after `Credentials`, stating no published numeric rate limit, linking `rr.policy("is_imo")` and `../request-policies.md#policies-by-provider`), `Licence stated by publisher` (`CC BY 4.0`, Icelandic Act No. 45/2018), and `Agency documentation`.
- **Verified live practical examples (checked live against IMO CloudFront, recording exact check date and exact outputs):**
  1. **Opening discharge example:** Retrieve one week of station-level discharge at **`V198`** (*Hvalá; Óp*, `quantity="discharge", variant="station"`) via `rr.find` → `rr.fetch(..., cache="bypass")`, showing exact preview CSV (`time`, `time_zone`, `value`, `unit`), `result.data.height`, and `result.issues` (`()` — or `[(issue.severity, issue.code) for issue in result.issues]` printing `[]`), plus a brief explanation of `cache="bypass"` / `"reuse"` / `"refresh"`.
  2. **Offline variant & metadata inspection snippet:** Short 4–6 line offline `rr.find` + `rr.series` + `rr.metadata` + `rr.pick` snippet showing how users inspect available stream variants (`station` vs `site` on discharge; `compiled` vs `sensor_*` on stage) without hitting the network.
  3. **Stage conversion & `is_imo.quality` annotations example:** Compact live-checked snippet on **`V414`** (`quantity="stage", variant="sensor_lb_s1"`, around a recent window containing the known live `NaN` / `quality_key=255` slot on `2026-12-01` or verified live window) demonstrating automatic `cm -> m` (`×0.01`) conversion (`source_unit="cm"`, `unit="m"`), `rr.annotations(result)`, `result.to_polars(annotations=True)` (`quality_key`, `quality_code`), and how unmeasured `NaN` slots are preserved without `NaN` in `result.data["value"]` and exposed via `rr.annotations(result, schema="is_imo.quality")`.
- **"What you can retrieve" table (verbatim shared header):**
  - Must use the exact header:
    ```markdown
    | Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
    ```
  - List all `11` admitted products (`Q_U_FULL_STATION` `variant="station"`, `Q_U_FULL_SITE` `variant="site"`, `W_U_FULL_STATION` `variant="compiled"`, the 7 raw stage sensors `W_L_SK` / `W_L_SK2` / `W_L_BR_S` / `W_L_LB_S` / `W_L_LB_S1` / `W_L_LB_S2` / `W_L_RD` with `variant="sensor_*"` and `cm` → `m`, and `TWATER_L` with `variant` unset and `°C` → `degC`).
  - Fill `Frequency` and `Statistic` with `Unknown` (never drop or rename columns), and explain concisely that single IMO streams mix daily, irregular chart-breakpoint, hourly, and 1–15 minute readings, so RivRetrieve leaves frequency and statistic unknown rather than guessing.
- **Required substantive sections (matching sibling pages):**
  - **Who measures, and who publishes:** Veðurstofa Íslands (Icelandic Meteorological Office, IMO) via its public KISTERS WISKI Web X static portal (`vedurstofa.wiskiweb.kisters.cloud`), no credentials required; `67` public river stations (`61` `V*` gauges + `6` `vhm*` site-level discharge entries; `187` available and `11` unavailable empty-store pairs in the packaged `2026-12-19` snapshot; lake `V459` Kleifarvatn and glacial lagoon `V416` Jökulsárlón II excluded; note co-owned station `V77` with Vegagerðin).
  - **Stage references, coordinates, and metadata:** Explain why `vertical_reference` and `vertical_datum` remain unknown across all stage products (published heights mix local staff-gauge zero with sea-level heights and shift mid-record at stations such as `V89`). Document `rr.metadata(selection)` fields (`station_name` `67/67`, `water_body_name` `52/67` from `river` with `"---"` placeholders normalized to null, WGS 84 `EPSG:4326` coordinates) and explain concisely why `drainage_area` (upstream copy-paste discrepancies and `0.0` sentinels) and `elevation` (unstated unit/datum and `0.0` sentinels) are withheld in v1.
  - **Record depth and availability:** Document verified reach back to `1932-09-01` for `V10` (*Svartá, Reykjafoss*, discharge and compiled stage), `1956-08-12` for site-level discharge (`vhm19`), `1998-10-01` for raw sensor stage (`V313`), and `1999-04-18` for water temperature (`V289`). Note that IMO's portal exposes no separate manual spot-gauging endpoint, that a listed station or example does not guarantee continuous coverage across other dates or series, and that `11` catalogued station-product pairs are marked `unavailable` because their upstream Zarr stores currently hold zero records.
  - **Time, missing values, and data status (`is_imo.quality`):** Document fixed UTC (`+00:00`) timestamps across the entire archive (including across Iceland's April 1968 timezone transition), how published `NaN` values are kept as unmeasured slots in `is_imo.quality` (`measured=False`, omitted from `result.data`), and list all 12 published IMO quality codes (`0`..`254`, plus unmapped integer keys such as `255` with `quality_code=None`) preserved without filtering or ranking.
  - **Terms and citation:** State `CC BY 4.0` under Icelandic Act No. 45/2018; quote IMO's verbatim citation requirement from `provider.json` (*"When open data from the Icelandic Meteorological Office is used under this licence, the source of the information (the Icelandic Meteorological Office), the name of the dataset, and the licence terms must always be cited."*); clearly label any RivRetrieve-composed suggested citation as a **suggested citation**; note that RivRetrieve's MIT licence applies to package code only.
  - **Sources:** Link the official IMO WISKI Web portal, IMO website (`en.vedur.is`), Creative Commons Attribution 4.0 (`CC BY 4.0`), Icelandic Act No. 45/2018 (`althingi.is`), and the private verification archive README (noting the `2026-12-19` catalogue snapshot date and live-example check date).

### 2.2 Navigation, Metadata Terms, and Coverage Map

1. **`docs/README.md`:** Add `- [Iceland: IMO (Veðurstofa Íslands)](providers/is_imo.md)` in alphabetical order between Germany and Ireland.
2. **`mkdocs.yml`:** Add `- Iceland (IMO): providers/is_imo.md` under `Providers` in alphabetical order between Germany and Ireland.
3. **`docs/station-metadata.md`:** Add an `is_imo` CC BY 4.0 attribution bullet in the closing Data rights terms list (lines 394–413, linking `providers/is_imo.md#terms-and-citation`), matching the existing `ee_est`, `ie_opw`, `it_arpae`, and `be_wal` entries.
4. **`docs/assets/coverage-map.png`:** Regenerate via `docs/scripts/coverage_map.py --out docs/assets/coverage-map.png` (using the small ~800 KB public Natural Earth 1:50m Admin 0 Countries ZIP) so Iceland is colored teal as implemented, and visually inspect the rendered PNG to confirm clean rendering.

---

## 3. Scope Boundaries and Explicit Exclusions

- **No provider code or catalogue edits:** `src/rivretrieve/_internal/providers/is_imo/` and its packaged `catalogue/` stay untouched (unless a genuine doc-contract bug surfaces, which must be reported clearly).
- **No `RivRetrieve/verification-evidence` changes:** All evidence and verification reports were already landed in Steps 1–6 (`295758c`).
- **No Step 8 work:** Do not open a PR against `main`, do not run Step 8 final alignment, and keep `#870` unchecked (`- [ ] 🚧`, updating only the note to *"Step 7 #1394 complete; next: Step 8 #1395"*).
- **No private data leaks:** Never mention hidden (`external_web_visible != true`) IMO station IDs or internal file paths.

---

## 4. Externally Observable Evidence of Success

1. `docs/providers/is_imo.md` contains the complete, live-verified English provider guide with zero em dashes, zero rhetorical contrastive negation, verbatim `"What you can retrieve"` header, `Request policy` opening table row, and verified outputs for `V198` discharge, offline variant discovery, and `V414` `cm -> m` + `is_imo.quality` annotations.
2. `docs/README.md`, `mkdocs.yml`, and `docs/station-metadata.md` link cleanly to `docs/providers/is_imo.md` (and `#terms-and-citation`), and `docs/assets/coverage-map.png` visually renders Iceland teal as implemented.
3. All documentation and contract checks pass cleanly on the PR and post-merge on `port/is-imo`:
   - `python scripts/generate_reference.py --check`
   - `python docs/scripts/metadata_fields.py --check`
   - `pytest --logic-only tests/test_documentation.py tests/test_coverage_map.py tests/test_reference_contracts.py`
   - `mkdocs build --strict` (zero warnings, zero broken links, zero anchor mismatches — after preparing the gitignored `docs/assets/station-explorer/{index.html,catalogue.json}` prerequisite required by `docs/hooks.py` per `docs/maintenance/station-explorer-preview.md`, building into a temporary `--site-dir` and removing generated local artifacts such as `docs/index.md` and `docs/assets/station-explorer/` so the working tree stays clean)
4. Independent PR review passes, PR merges into `port/is-imo` (zero unintended closing references), Effort `#1394` is explicitly closed only after post-merge target verification, and `#870` is updated (still `- [ ] 🚧`, next: Step 8 `#1395`).

---

## 5. Open Implementation Details

Left to the implementing agent within the constraints above:
- Exact recent 7-day date window for the `V198` opening example and exact short date/hour window for the `V414` `W_L_LB_S1` annotations/unmeasured-slot example (checked live against IMO CloudFront on the implementation date).
- Exact wording and section sub-headings inside `docs/providers/is_imo.md`, provided all required anchors (`#terms-and-citation`, etc.), verbatim table header, and `docs/AGENTS.md` prose rules are satisfied.
