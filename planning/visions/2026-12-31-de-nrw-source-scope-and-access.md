# Germany (North Rhine-Westphalia): LANUK OpenGeodata (`de_nrw`) — source, scope and access

Establish Step 1 of the `de_nrw` provider port: who measures and publishes
North Rhine-Westphalia's checked hydrological time series, which products,
catchments, and stations RivRetrieve will cover in v1, which programmatic
routes and access kind are adopted, and under what licence and terms the data
may be reused. Later Efforts build the station catalogue, series semantics,
retrieval behavior, provider integration, verification, and user documentation
on this boundary.

Verified completion of the Step 1 work below completes
[#1771](https://github.com/RivRetrieve/RivRetrieve/issues/1771), Step 1 of
[Program #461](https://github.com/RivRetrieve/RivRetrieve/issues/461) (tracked
in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)); publishing
this vision alone does not. Follow
[Step 1 of the provider-port guide](../../docs/maintenance/provider-ports.md#1-source-scope-and-access)
and [docs/maintenance/evidence.md](../../docs/maintenance/evidence.md).

In `RivRetrieve/RivRetrieve`, target `port/de-nrw` as the base branch for all
PRs in Steps 1–7 (**never `main`**). `port/de-nrw` exists on GitHub (branched
from `main`); reuse it. Step 1 itself makes **no provider code or catalogue
changes in `RivRetrieve/RivRetrieve`**; its deliverables are the verified
Step 1 originals and initial continuing private research record in
`RivRetrieve/verification-evidence`, keeping tracker `#870` current (marked
`- [ ] 🚧` when Step 1 execution starts), and the safe public handoff summary
on `#1771`. Earlier exploratory notes in `#461` (`2026-09-30`) are leads to
verify against retained genuine originals, not adopted authority.

## Source and access

- **Publisher and platform:** **Landesamt für Natur, Umwelt und Klima
  Nordrhein-Westfalen (LANUK NRW)** — officially renamed from *Landesamt für
  Natur, Umwelt und Verbraucherschutz Nordrhein-Westfalen* (LANUV NRW) on
  `2025-04-01` (older file headers and station-table values still reference
  `LANUV`). Static files are published anonymously over HTTPS on
  **OpenGeodata.NRW** (operated by IT.NRW) under
  `https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/`.
- **Provider identity and adopted access kind:**
  - `provider_id = "de_nrw"`, `countries = ("DEU",)`,
    `required_credentials = ()`, `optional_credentials = ()`.
  - Adopt anonymous **`BulkStore`** (following `pl_imgw` and `es_cedex`):
    `rr.download("de_nrw")` discovers catchment-decade ZIP archives dynamically
    from `hydro/q/index.json` and `hydro/w/index.json`, downloads all archive
    files once, and streams them into a local compiled observation store.
  - **Why `BulkStore` rather than `LiveStages`:** `hydro/` bundles multi-station
    catchment-decade ZIPs (up to `49` Ruhr stations sharing `20` ZIPs totalling
    `270.8 MiB`, max `50.68 MiB` per ZIP; `42` Lippe stations sharing `24` ZIPs
    totalling `159.0 MiB`). Because `LiveStages` caches parsed rows per
    requested `(station, product, window)` rather than raw multi-station ZIPs,
    unbatched per-station loops across NRW would amplify transfers ~28×
    (~`4,900` downloads / ~`39 GiB`) instead of downloading `262` ZIPs
    (`1.39 GiB`) once. With `hygon/` excluded from v1, `de_nrw` is strictly a
    periodic batch archive matching RivRetrieve's `BulkStore` precedent
    (`pl_imgw`, `es_cedex`) and requires zero shared-engine modifications.
- **Route inventory and reachability (probed `2026-12-31`; retain and verify
  in Step 1):**
  - `https://www.opengeodata.nrw.de/robots.txt`: `HTTP 200`, `0` bytes
    (unrestricted).
  - `oberflaechengewaesser/index.json`: lists `12` folders (`hydro` and `hygon`
    plus `10` out-of-scope folders).
  - `hydro/index.json`: lists folders `q` (*Geprüfte Zeitreihen der Abflüsse*)
    and `w` (*Geprüfte Zeitreihen der Wasserstände*) plus station tables
    `Hydrologische-Stationen-NRW_EPSG25832_CSV.zip` (`13,088` bytes, stamped
    `2024-06-12`) and `Hydrologische-Stationen-NRW_EPSG25832_Shape.zip`
    (`28,966` bytes, stamped `2024-06-12`). Note reconciliation vs. `#461`:
    `hydro/index.json` currently publishes
    `Hydrologische-Stationen-NRW_EPSG25832_Shape.zip`, not
    `Abfluss_MetaDaten_Pegel_EPSG25832_Shape.zip`.
  - `hydro/q/index.json`: `16` catchment datasets, `130` ZIPs, `773.1 MiB`
    total (median `2.91 MiB`, p90 `17.50 MiB`, max `50.68 MiB` for
    `Ruhreinzugsgebiet-NRW-Q_2010-2019_EPSG25832_CSV.zip`), spanning
    `1910-1919` (*Lippeeinzugsgebiet*) through `2020-2029`, refreshed
    `2026-12-25` (sampled `Ahrhütte-Neuhof` reaches `2026-10-31`).
  - `hydro/w/index.json`: `16` catchment datasets, `132` ZIPs, `617.6 MiB`
    total (median `1.28 MiB`, p90 `15.29 MiB`, max `36.82 MiB` for
    `Ruhreinzugsgebiet-NRW-W_2010-2019_EPSG25832_CSV.zip`), spanning
    `1900-1909` (*Emseinzugsgebiet*) through `2020-2029`, refreshed
    `2026-12-25` (sampled `Feudingen` reaches `2026-11-02`).
  - Combined `hydro/` archive: `262` ZIPs, `1.39 GiB` compressed (one UTF-8
    semicolon-delimited CSV per station inside each ZIP; `Hydrologische-Stationen-NRW_EPSG25832.csv`
    is CP1252/Windows-1252 encoded).
- **Request pacing and published limits:** No numeric request-rate limit is
  published on `opengeodata.nrw.de`. Use polite sequential pacing during Step 1
  captures and adopt a conservative bounded-parallel `PublisherServicePolicy`
  for `bulk_index`, `bulk_download`, and `catalogue_capture` (aligned with
  `pl_imgw` / `es_cedex`) in Steps 4–5 unless throttling is observed.

## Settled product and station scope

### In-scope observation products (v1)

Scope v1 strictly to LANUK's checked (*geprüft*) `hydro/` archives. Working
scope descriptions below come from the `open.nrw` dataset metadata and live
samples; formal `SourceIdentity`, `PhysicalFacts`, irregular 5–15 min +
inserted event/daily-max cadence semantics, `+01:00` time-zone checks across
seasons and decades, missing-value rules (`NA`), and vertical datum semantics
are established independently in Step 3
([#1778](https://github.com/RivRetrieve/RivRetrieve/issues/1778)).

1. **Checked river discharge (`hydro/q/`):** *Geprüfte Zeitreihen der
   Abflüsse*, `value[m³/s]`, `1910–2026` (`16` catchments, `130` ZIPs).
2. **Checked river stage (`hydro/w/`):** *Geprüfte Zeitreihen der
   Wasserstände*, `value[cm]`, `1900–2026` (`16` catchments, `132` ZIPs).

### In-scope stations and overlap context

- **Candidate station universe:** `Hydrologische-Stationen-NRW_EPSG25832_CSV.zip`
  lists `281` rows across `17` catchment names in `EPSG:25832` (`pyproj>=3.8.0`
  and `PyprojCrsConversion` are already on `main`, so projected CRS
  reprojection is unblocked). Note that `Emschereinzugsgebiet_NRW` (`1` row in
  the station CSV) has no catchment dataset in `hydro/q/index.json` or
  `hydro/w/index.json`; Step 2 ([#1777](https://github.com/RivRetrieve/RivRetrieve/issues/1777))
  reconciles exact station-to-archive membership across all `262` ZIPs rather
  than assuming every listed station has published observations.
- **Overlap with implemented German providers:**
  - `de_niwis` ([#1375](https://github.com/RivRetrieve/RivRetrieve/issues/1375),
    merged): `46 / 46` (`100%`) of `de_niwis`'s `DENW` daily-mean gauges
    (`1991–present`) match `hydro/`'s 13-digit NRW station IDs; `de_nrw`
    expands NRW coverage to LANUK's full checked state network (~`280` gauges,
    back to `1900`/`1910`, high-resolution cadence).
  - `de_pegelonline` ([#874](https://github.com/RivRetrieve/RivRetrieve/issues/874),
    merged): covers federal waterways (Rhine, Weser, etc.) running through NRW.
  - Document both overlaps clearly for users in Step 7
    ([#1783](https://github.com/RivRetrieve/RivRetrieve/issues/1783)).

### Explicit exclusions (out of v1 scope)

- **`hygon/` (*Hydrologische Rohdaten*, raw rolling stage and water
  temperature):** Excluded from `de_nrw` v1. LANUK's official `open.nrw`
  dataset record (`44fd75ca-f306-424d-aeec-4f6854306277`) explicitly warns that
  `hygon/` holds unverified raw data unsuitable for simulations, calculations,
  or analyses; it retains only a rolling 2-month (sub-daily) / 2-year (daily)
  window refreshed daily at `05:09`, carries no discharge, and conflicts with
  `BulkStore` (recompiling `1.39 GiB` daily to refresh `11 MiB` of rolling raw
  data is not viable). If raw NRW water temperature or recent raw stage is ever
  wanted later, evaluate it as a separate `LiveStages` provider rather than
  coupling it into `de_nrw`.
- **Non-hydrological / derived folders under `oberflaechengewaesser/`:**
  `reg_abflusskennwerte` (derived regionalised discharge statistics),
  `gebietsniederschlaege` (areal precipitation), `badegewaesser` (bathing
  waters), `gues` and `ueberwachung` (water-quality / alarm monitoring),
  `gsk3c`, `gsk3e`, `fg-typen`, `struktur`, and `bauwerke` (river maps and
  hydraulic structures).

## Terms, licence, and attribution

Live `open.nrw` CKAN checks on `2026-12-31` established identical open terms
for both in-scope datasets:

- **Discharge (`hydro/q/`):** `open.nrw` dataset
  `86fb0ea0-7f6e-462a-bad1-80496a5ac1ff` (*Hydrologie NRW: Geprüfte Zeitreihen
  der Abflüsse*, GDI-DE GUID
  `https://registry.gdi-de.org/id/de.nw/273c8c89-1e4e-4cbc-b49b-32970504dd54`,
  `modified: 2026-11-05`).
- **Stage (`hydro/w/`):** `open.nrw` dataset
  `90dd4fb9-1182-455c-9154-ff465c1fe33d` (*Hydrologie NRW: Geprüfte Zeitreihen
  der Wasserstände*, GDI-DE GUID
  `https://registry.gdi-de.org/id/de.nw/3f67edc8-fbe9-44e0-8af9-1313e34f5413`,
  `modified: 2026-11-05`).
- **Licence:** Both declare **Datenlizenz Deutschland – Zero – Version 2.0**
  (`http://dcat-ap.de/def/licenses/dl-zero-de/2.0`,
  `https://www.govdata.de/dl-de/zero-2-0`), permitting unrestricted commercial
  and non-commercial reuse and redistribution with no mandatory attribution.
- **Verbatim provenance & citation rule:** Retain raw recordings of the
  `open.nrw` CKAN JSON responses (and GDI-DE / `govdata.de/dl-de/zero-2-0`
  licence page) in `RivRetrieve/verification-evidence`. Verify any
  `verified_public_recording` `exact_text` verbatim in German against raw
  retained bytes (never translate or paraphrase inside `exact_text`). Leave
  `citation = null` unless a publisher-prescribed citation or exact instruction
  about whom to credit appears in retained official metadata; label any
  RivRetrieve-composed citation as a suggested citation in Step 7.
- **Agency correspondence:** Proceed without contacting LANUK. Do not send
  external correspondence without explicit maintainer authorization.

## Downstream handoffs (out of Step 1 scope)

- **Step 2 ([#1777](https://github.com/RivRetrieve/RivRetrieve/issues/1777)):**
  Reproducible v4 catalogue plugin (`catalogue_build.py`, `generate_catalogue.py`,
  `origins.py`), `EPSG:25832` reprojection via `PyprojCrsConversion`, CP1252
  CSV vs. `_Shape.zip` field audit (checking whether `_Shape.zip` adds river
  name or vertical datum), exact station-to-archive membership across all
  `262` ZIPs (resolving the `Emschereinzugsgebiet_NRW` row and `#NV` / `EZG=0`
  sentinels), curated `StationMetadataField` definitions + private
  `declarations/de_nrw/station_metadata.json`, and `provider.json` provenance
  parity.
- **Step 3 ([#1778](https://github.com/RivRetrieve/RivRetrieve/issues/1778)):**
  `SourceIdentity`, `PhysicalFacts`, and admission rules for `hydro/q/`
  (`m³/s`) and `hydro/w/` (`cm`), verifying irregular 5–15 min + event/daily-max
  cadence semantics, `+01:00` fixed offset vs. DST across seasons and early
  1900s decades, `NA` missing-value handling, and `Nullpunkt` vertical datum.
- **Step 4 ([#1779](https://github.com/RivRetrieve/RivRetrieve/issues/1779)):**
  Dynamic `hydro/{q,w}/index.json` discovery, `BulkStore` `source_vintage` /
  freshness contract, duplicate decade-boundary check, streaming
  per-catchment/station compilation (~`360M` rows), error/corrupt-ZIP handling,
  and disk/memory sizing.
- **Steps 5–8 ([#1781](https://github.com/RivRetrieve/RivRetrieve/issues/1781)–[#1784](https://github.com/RivRetrieve/RivRetrieve/issues/1784)):**
  `BulkStore` provider integration inside `src/rivretrieve/_internal/providers/de_nrw/`
  (zero shared-engine edits on `port/de-nrw`), genuine retained-evidence
  verification + bounded independent comparison (`CAMELS-DE` / `de_niwis` with
  `n > 0` overlapping pairs and a genuine 1900s/1910s historical-depth check),
  user documentation (`docs/providers/de_nrw.md`), and Step 8 manual review
  (assign `@thiagovmdon` when ready) before merging `port/de-nrw` into `main`
  and ticking `#870`.

## Evidence, verification, and handoff

No `de_nrw` record exists yet in the private
[verification-evidence](https://github.com/RivRetrieve/verification-evidence)
repository. Follow `verification-evidence`'s own branch and archive-intake
conventions during Step 1, targeting `main` in `RivRetrieve/verification-evidence`
(for example via an effort branch such as `effort/1771-de-nrw-source-access`
branched from and merged into `verification-evidence` `main`):

1. **Mark Step 1 in progress on tracker `#870` when execution starts:** Fetch
   the latest body of [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870)
   immediately before editing and change only `de_nrw`'s line from `- [ ]` to
   `- [ ] 🚧`, appending a short status note naming `port/de-nrw` and `#1771`
   per [provider-ports.md](../../docs/maintenance/provider-ports.md#keep-the-provider-ports-tracker-current).
2. **Acquire and archive genuine Step 1 originals:** Stage temporary captures
   and the independent `archive fetch` validation directory **outside source
   checkouts** per `docs/maintenance/evidence.md`. Capture, publish, and
   register manifest-bound originals with receipts in
   `RivRetrieve/verification-evidence` (validated via `python -B -m archive validate`
   and an independent `python -B -m archive fetch` SHA-256 parity check, then
   cleaning temporary staging directories) covering:
   - `https://www.opengeodata.nrw.de/robots.txt`;
   - Directory manifests: `oberflaechengewaesser/index.json`,
     `hydro/index.json`, `hydro/q/index.json`, `hydro/w/index.json`, and
     `hygon/index.json` (lightweight exclusion witness);
   - Station-table originals:
     `hydro/Hydrologische-Stationen-NRW_EPSG25832_CSV.zip` and
     `hydro/Hydrologische-Stationen-NRW_EPSG25832_Shape.zip` (inspecting
     whether `_Shape.zip` adds fields beyond the CP1252 CSV);
   - Small genuine observation ZIP samples (not the full `1.39 GiB` archive
     during Step 1): at least one small recent (`2020-2029`) and one small
     historical (e.g., `1910-1919` / `1900-1909` or `1950-1959`) ZIP from both
     `hydro/q/` and `hydro/w/` across distinct catchments;
   - Official licence and terms recordings: `open.nrw` CKAN `package_show` JSON
     (`https://open.nrw/api/3/action/package_show?id=<uuid>`) for
     `86fb0ea0-7f6e-462a-bad1-80496a5ac1ff` (`hydro/q`),
     `90dd4fb9-1182-455c-9154-ff465c1fe33d` (`hydro/w`), and
     `44fd75ca-f306-424d-aeec-4f6854306277` (`hygon` raw-data warning witness),
     plus `https://www.govdata.de/dl-de/zero-2-0` (and GDI-DE ISO metadata XML
     if directly reachable) to verify `dl-de/zero-2-0` terms and confirm
     whether any publisher-prescribed citation or credit instruction exists.
   - If newer `hydro/` file timestamps, ZIP counts, or station-list editions
     are live on capture day with the same directory/CSV structure and open
     `dl-de/zero-2-0` licence, record the actual retained counts and sizes and
     note the delta against `2026-12-31`; pause and escalate to the maintainer
     only on a material contradiction (such as revoked open terms, removed
     `hydro/` routes, or newly blocked access).
3. **Create the single continuing private research record:** Author
   `research/de-nrw-source-access.md` in `RivRetrieve/verification-evidence`
   (merged to `main` via PR), strictly scoped to Step 1 (verified LANUK / IT.NRW
   publisher facts, `robots.txt`, full `hydro/q` and `hydro/w` inventory and
   size/cadence summary, settled `BulkStore` + `hydro/`-only v1 scope and
   `hygon/` exclusion rationale, verbatim `dl-de/zero-2-0` terms and dataset
   notes verified against raw retained bytes, dated live checks, reconciliation
   against `#461`, overlap with `de_niwis` / `de_pegelonline`, and material
   unknowns with downstream impacts). Later Efforts extend this same file
   rather than creating parallel records.
4. **Public handoff:** Once the retained Step 1 originals are published and
   merged alongside `research/de-nrw-source-access.md` in
   `RivRetrieve/verification-evidence` and substantiate every source, access,
   terms, and scope claim above, post a concise, safe public handoff summary on
   [#1771](https://github.com/RivRetrieve/RivRetrieve/issues/1771) (keeping
   private originals out of public issues and this repository), mark `#1771`
   complete (closed), and keep `#870` marked `- [ ] 🚧` (never ticked until
   Step 8 merges into `main`).

Step 1 is complete when the manifest-bound Step 1 originals and continuing
private research record in `RivRetrieve/verification-evidence` substantiate every
source, access, terms, and scope claim above, `#870` is current, and the safe
public handoff summary is posted on `#1771`. Stop at the Step 1 handoff; do not
begin Steps 2–7.
