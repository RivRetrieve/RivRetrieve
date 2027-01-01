# Vision: Germany (North Rhine-Westphalia) LANUK OpenGeodata (`de_nrw`) — User Documentation

- **Associated Effort:** [RivRetrieve/RivRetrieve#1783](https://github.com/RivRetrieve/RivRetrieve/issues/1783) (Step 7 of Program [RivRetrieve/RivRetrieve#461](https://github.com/RivRetrieve/RivRetrieve/issues/461), tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870))
- **Target branch:** `port/de-nrw` in `RivRetrieve/RivRetrieve` (never `main`).
- **Prior completed visions on `port/de-nrw`:**
  - Step 1: `planning/visions/2026-12-31-de-nrw-source-scope-and-access.md` (PR `#1788`, `#1771` closed)
  - Step 2: `planning/visions/2026-12-31-de-nrw-station-catalogue-and-metadata.md` (PR `#1791` / `#1796`, `#1777` closed)
  - Step 3: `planning/visions/2026-12-31-de-nrw-series-identity-and-physical-meaning.md` (PR `#1800` / `#1809`, `#1778` closed)
  - Step 4: `planning/visions/2026-12-31-de-nrw-retrieval-behavior.md` (PR `#1814` / `#1816`, `#1779` closed)
  - Step 5: `planning/visions/2026-12-31-de-nrw-provider-integration.md` (PR `#1821` / `#1823`, `#1781` closed)
  - Step 6: `planning/visions/2026-12-31-de-nrw-verification.md` (PR `#1826` / `#1850`, `RivRetrieve/verification-evidence#355`, `#1782` closed, `port/de-nrw` at `2d076622`)
- **Completion designation:** Implementing and verifying this vision completes Effort [#1783](https://github.com/RivRetrieve/RivRetrieve/issues/1783). Do not tick [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870) to `[x]` (it remains `- [ ] 🚧` until Step 8 merges into `main`).

---

## 1. Objective and Why It Matters

Deliver complete, accurate, user-facing documentation for `de_nrw` (Germany, North Rhine-Westphalia: LANUK NRW OpenGeodata) on `port/de-nrw` so hydrology users can understand what data `de_nrw` provides, how to prepare and query its local bulk store, how time zones, native units, vertical references, value states, station metadata, and terms work, and how `de_nrw` relates to `de_niwis` and `de_pegelonline` — without reconstructing Steps 1–6 maintainer records.

Step 6 finalized `provider.json["bulk_observations"]` and recertified the Format v4 `catalogue/`, leaving `port/de-nrw` ready for a strictly documentation-only Step 7 PR that brings every documentation, link, coverage-count, and strict `mkdocs` build check to green ahead of the Step 8 manual-review stop gate ([#1784](https://github.com/RivRetrieve/RivRetrieve/issues/1784)).

---

## 2. Scope Boundaries and Explicit Exclusions

- **In scope (`RivRetrieve/RivRetrieve` → `port/de-nrw`):**
  - Author `docs/providers/de_nrw.md` matching existing bulk provider guides (`docs/providers/es_cedex.md`) and `docs/AGENTS.md` prose rules.
  - Wire `de_nrw` in alphabetical Germany order in `docs/README.md`, `mkdocs.yml`, and `README.md` (updating provider count from `forty-six` to `forty-seven` in `thirty-four` countries, adding the `de_nrw` row with `251` stations and `Bulk download`, and noting German provider overlap), plus a concise cross-reference to `de_nrw` in `docs/providers/de_niwis.md`.
  - Run `scripts/generate_reference.py` to regenerate `docs/_generated/reference-tables.md` and `docs/request-policies.md` (`57` service-policy rows), update `docs/request-policies.md` `Shared transport defaults` prose (listing `de_nrw.opengeodata_nrw` alongside the existing bulk services with `stream_read_timeout_seconds=120.0` and `stream_chunk_bytes=262_144` and updating the built-in service count), regenerate `docs/station-metadata.md` via `docs/scripts/metadata_fields.py --write` (linking ``[`de_nrw`](providers/de_nrw.md)`` once the provider page exists), update `docs/catalogue-provenance.md` (`46` → `47` providers, `4` → `5` bulk stores), and update the service-policy row count assertion (`56` → `57`) in both `tests/test_documentation.py` (`line 271`) and `tests/test_reference_contracts.py` (`line 238`).
  - Verify `docs/scripts/metadata_fields.py --check`, `scripts/generate_reference.py --check`, `tests/test_documentation.py`, `tests/test_coverage_map.py`, and `tests/test_reference_contracts.py` (including strict `mkdocs` site build).
- **Explicit exclusions:**
  - **Zero `src/` edits** (no provider code, shared engine, or catalogue changes).
  - **Zero `RivRetrieve/verification-evidence` edits.**
  - **No `docs/assets/coverage-map.png` redraw required:** Germany (`DEU`) is already shaded solid green (`IMPLEMENTED`) via `de_bayern`, `de_niwis`, `de_pegelonline`, and `de_rlp`; the map shades countries binary implemented/coming soon without numeric labels.
  - **Step 8 (`#1784`)** remains untouched as the manual-review stop gate.

---

## 3. Settled Documentation Requirements

### 3.1 `docs/providers/de_nrw.md` Layout, Prose Rules, and Verified Example
Follow `docs/AGENTS.md` strictly: factual, explanatory hydrology voice, **no em dashes**, no rhetorical contrastive negation, exact API names, and verified practical example output. Reuse shared provider-page layout verbatim (`docs/maintenance/provider-ports.md` Step 7 and `docs/providers/es_cedex.md`):

- **Opening summary table** containing:
  - `Provider`: `` `de_nrw` ``
  - `Country`: Germany
  - `Published by`: Landesamt für Natur, Umwelt und Klima Nordrhein-Westfalen (LANUK NRW, formerly LANUV NRW until 1 April 2025)
  - `Quantities`: Checked sub-daily discharge and stage
  - `Stations in the catalogue`: `251` (all `251` with selectable checked series; availability depends on period)
  - `Station metadata`: Station name, catchment area (`km²`), and gauge-zero elevation (`m`, vertical datum unknown), plus nine extra attributes via `extra=True`. Link `[Fields by provider](../station-metadata.md#fields-by-provider)` and cite `rr.metadata_fields("de_nrw")`.
  - `Credentials`: None
  - `Request policy` (directly after `Credentials`): State that LANUK NRW and IT.NRW publish no numeric request-rate limit on `opengeodata.nrw.de`, cite `rr.policy("de_nrw")`, and link `[Policies by provider](../request-policies.md#policies-by-provider)`. Do not repeat RivRetrieve's operating-recommendation defaults (`minimum_interval_seconds`, `max_in_flight`, etc.) in prose.
  - `Access`: Explicit 16-catchment LANUK NRW archive download, then local retrieval
  - `Licence`: Datenlizenz Deutschland – Zero – Version 2.0 (`dl-de/zero-2-0`); no mandatory attribution. Link `#terms-and-citation`.
  - `Agency documentation`: Official OpenGeodata.NRW `hydro/` index and `open.nrw` CKAN dataset records (`86fb0ea0-7f6e-462a-bad1-80496a5ac1ff` and `90dd4fb9-1182-455c-9154-ff465c1fe33d`).
- **Verified worked example:**
  - Show `rr.download("de_nrw")` followed by `rr.find(provider="de_nrw", station="2718193000100")` (*Ahrhütte-Neuhof*) and `rr.fetch(..., start=..., end=..., cache="bypass")` returning both `discharge` (`m3/s`) and `stage` (`cm` converted to `m`), `time_zone="+01:00"`, and the expected `[('info', 'provenance.citation_not_established')]` issue list.
  - Verify the exact example output programmatically against genuine LANUK NRW bytes (either retained Step 3 `Ahr` witness ZIPs compiled into a temporary store or a direct live fetch of the small `Ahreinzugsgebiet-NRW-{Q,W}_2020-2029` ZIPs) so every printed number and timestamp is verified verbatim. State clearly that a single station/window example does not prove continuous coverage.
- **Required sections & factual coverage:**
  - **Who measures, and who publishes:** LANUK NRW (renamed from LANUV NRW on 1 April 2025; older station-table strings still carry `LANUV`), OpenGeodata.NRW (operated by IT.NRW), scope of checked `hydro/q/` and `hydro/w/` archives, explicit exclusion of `hygon/` (*Hydrologische Rohdaten*) noting LANUK's official unsuitability warning, exclusion of the 10 non-hydrological folders, and overlap with `de_niwis` (`46 / 46` `DENW` gauges match `de_nrw` 13-digit IDs) and `de_pegelonline` (federal waterways).
  - **Downloading the archive:** Explain `rr.download("de_nrw")` (`262` catchment-decade ZIPs across `16` catchments, `~1.39 GiB` compressed; verified `2026-12-31` snapshot compiled `338,049,145` rows into a `~3.2 GB` local store with `~8.5 GB` peak temporary disk usage and roughly `~55 min` wall time on verification hardware; RivRetrieve checks for `12 GB` free working space before downloading), `RIVRETRIEVE_CACHE_DIR`, `rr.cache_status("de_nrw")` (`source_vintage = None`), `cache="bypass"` / `cache="reuse"` vs `cache="refresh"` refusal, and atomic replacement / failure preservation.
  - **What you can retrieve:** Exact canonical table header:
    `| Quantity filter | Source field / \`variant\` | Frequency | Statistic | Source unit | Returned unit |`
    filling `Frequency` and `Statistic` with `Unknown`, documenting all 5 native unit headers (`value[m³/s]` and `value[l/s]` → `m3/s`; `value[cm]`, `value[mm]`, and `value[m]` → `m`), station counts (`251`: `246` discharge, `243` stage; `238` both, `8` discharge-only, `5` stage-only), historical span (`1900–2026`), coordinate lineage (`232` `EPSG:25832` → `EPSG:4326`, `12` `OpenHygon` `EPSG:4326`, `7` archive-only gauges with `crs="unknown"` and null coordinates), and concise station-metadata caveats (`water_body_name` and `elevation_datum` absent; verbatim numeric sentinels `EZG = 0.0`, `Nullpunkt = 0.0` and `9999.9`; unknown-unit `GewS`; directing readers to `rr.metadata_fields("de_nrw")` without hand-duplicating the generated field glossary).
  - **Time, values, and store receipts:** Fixed CET (`+01:00`) year-round across `1910–2026` (no summer DST shift) plus legacy naive timestamps (`time_zone="unknown"`) on `3448310000300` *Gravenhorst-Ostfeld* (`1900–1902`), irregular breakpoint / 5–15 min + inserted daily maxima cadence (explaining why `frequency`, `statistic`, and `temporal_support` remain `unknown`, and advising time-weighted integration rather than simple arithmetic mean when aggregating to daily means), stage above gauge zero (`vertical_reference="gauge_zero"`, negative stage preserved verbatim, vertical datum unknown), value states (`0.0`, negative stage, `NA` → `None` / `published_null`, absent timestamps, verbatim preservation of published within-CSV duplicate timestamps such as `2799222000100` *Kranenburg* `1977-04-12T15:36:00+01:00`), absence of observation/series annotations, and optional `receipts=True` Parquet store excerpts retaining raw `hydro.station_name` and `hydro.value`.
  - **Terms and citation:** `Datenlizenz Deutschland – Zero – Version 2.0` (`dl-de/zero-2-0`, unrestricted reuse with no conditions), `"quelle": ""` → `result.provenance.citation` is `None` (explaining `provenance.citation_not_established`), RivRetrieve MIT software licence boundary, and a clearly labeled **Suggested citation** composed by RivRetrieve.
  - **Sources:** Checked publisher URLs (`2026-12-31`) and link to the private verification archive.

### 3.2 Navigation, README, Generated Tables, and Doc Tests
- `docs/README.md`: add `- [Germany (North Rhine-Westphalia): LANUK NRW](providers/de_nrw.md)` in alphabetical Germany order.
- `mkdocs.yml`: add `- Germany (North Rhine-Westphalia, LANUK NRW): providers/de_nrw.md` in alphabetical Germany order.
- `README.md`: update `forty-six` to `forty-seven` providers in `thirty-four` countries, add `| Germany | Landesamt für Natur, Umwelt und Klima Nordrhein-Westfalen (LANUK NRW) | \`de_nrw\` | 251 | Bulk download |` in alphabetical order, and add a brief NRW overlap/scope footnote with an absolute `https://rivretrieve.github.io/providers/de_nrw/` link (required by `test_readme_links_work_outside_the_repository`).
- `docs/providers/de_niwis.md`: add `[Germany (North Rhine-Westphalia): LANUK NRW (\`de_nrw\`)](de_nrw.md)` alongside the existing `de_bayern` and `de_rlp` cross-references.
- Regenerate `docs/_generated/reference-tables.md` and `docs/request-policies.md` via `scripts/generate_reference.py` (`57` rows in the service-policies table), and update `docs/request-policies.md`'s `Shared transport defaults` paragraph to reflect `56` built-in services and include `de_nrw.opengeodata_nrw` in the `stream_read_timeout_seconds=120.0` and `stream_chunk_bytes=262_144` streaming-default exceptions.
- Regenerate `docs/station-metadata.md` via `docs/scripts/metadata_fields.py --write` so the `de_nrw` overview row links to `providers/de_nrw.md`, then confirm `docs/scripts/metadata_fields.py --check` passes.
- Update `docs/catalogue-provenance.md` enrolled counts (`46` → `47` providers across `34` countries, `4` → `5` bulk stores including Germany NRW).
- Update the service-policy row count assertion (`56` → `57`) in both `tests/test_documentation.py` (`assert len(data_rows) == 57`) and `tests/test_reference_contracts.py` (`assert len(rows) == 57`).

---

## 4. Externally Observable Evidence of Success

- `RivRetrieve/RivRetrieve` PR merged into `port/de-nrw` (zero `src/` edits) passing:
  - `scripts/generate_reference.py --check`
  - `docs/scripts/metadata_fields.py --check`
  - `pytest -q tests/test_documentation.py tests/test_coverage_map.py tests/test_reference_contracts.py` (including strict `mkdocs` site build, README absolute link check, local anchor validation, Python syntax check, and `README.md` count parity)
  - `ruff check tests/test_documentation.py tests/test_reference_contracts.py`
  - Independent PR review (`APPROVE`), post-merge target verification on `port/de-nrw`, and Effort [#1783](https://github.com/RivRetrieve/RivRetrieve/issues/1783) closed (`COMPLETED`).
