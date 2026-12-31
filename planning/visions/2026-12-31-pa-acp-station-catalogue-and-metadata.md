# Panama Canal Authority (`pa_acp`) station catalogue and metadata

Build a reproducible offline catalogue of the river gauges published by the Autoridad del Canal de Panamá (ACP), so users can find a station and its series without contacting ACP's portal. Verified completion of this vision completes [#1798](https://github.com/RivRetrieve/RivRetrieve/issues/1798); publishing it does not.

This is Step 2 of [Program #1153](https://github.com/RivRetrieve/RivRetrieve/issues/1153), tracked in [#870](https://github.com/RivRetrieve/RivRetrieve/issues/870). Follow [provider-port Step 2](../../docs/maintenance/provider-ports.md#2-station-catalogue-and-metadata), the [evidence process](../../docs/maintenance/evidence.md) and the [catalogue provenance rules](../../docs/catalogue-provenance.md). The completed [Step 1 vision](2026-12-31-pa-acp-source-scope-and-access.md) settles source, product scope and terms; those decisions stand.

All pull requests in this repository target `port/pa-acp`, never `main`. Provider work stays out of the shared engine.

## Stations

Include these 14 gauges, identified by the portal's `LocationIdentifier`:

`ALA`, `BURA`, `CAN`, `CDL`, `CHI`, `CHR`, `CNT`, `CQA`, `GRM`, `GTC`, `LMA`, `PEL`, `THE`, `TIN`.

A station is admitted when ACP treats it as a river gauge and the portal lists at least one continuous series for it within Step 1's scope. Exclude everything else on the portal. In particular:

- `BAT` (Batatilla), the fifteenth gauge named in #1153, lists only `Field Visits`, which are out of scope.
- The portal's `Hydrology Station` type also covers lake gauges, locks, water-treatment and water-use sites, rain gauges, and virtual and test locations. The type alone does not admit a station.
- An exploratory check of ten more hydrology stations (`ASA`, `CCA`, `GAM`, `GUA`, `HUM`, `ILC`, `MAD`, `PMG`, `RAI`, `SRO`) found no river discharge, river stage or water temperature series.
- One of those ten, `SRO` (Santa Rosa), is also labelled a river gauge on the Chagres in the yearbook. It stays out because the portal showed only precipitation there. If the retained series list shows an in-scope series, bring it to the maintainer.

### Alhajuela (`ALA`)

Include `ALA`, because ACP labels it as a river gauge:

- the 2024 yearbook (*Anuario Hidrológico 2024*) lists it as "Fluviográfica" on the river Chagres, with river level (`F`) rather than lake or tide level (`L`) among its parameters;
- the portal files its level under `Height of Gauge (River Stage)`, whereas Gamboa's (`GAM`) is under `Lake-Res elevation`.

It lies below Madden dam, and its level is often close to that of Gatún Lake. In an exploratory comparison for November and December 2026, it was typically 0.2 to 0.3 ft above the Gatún and Gamboa lake levels, but ranged from about 0.6 ft below to 1.5 ft above.

Tell users about this on the provider's documentation page only, written in [Step 7 (#1804)](https://github.com/RivRetrieve/RivRetrieve/issues/1804), and state that it is RivRetrieve's observation, not ACP's. Do not add it to station metadata, annotations or fetch issues, which carry what the source says. If ACP is found to document the influence itself, its own statement may become a station field.

## Names and coordinates

Keep portal station names exactly as published, including missing accents such as `Los Canones`.

Use the portal's `LocX` and `LocY` unchanged and label all 14 stations `EPSG:4326`. The portal does not name a coordinate system, so the support is indirect and must be recorded as such:

- The 2024 yearbook states that the coordinates of ACP's hydrometeorological stations are referenced to WGS84. Its station table repeats this and says horizontal coordinates were last verified in 2024.
- Nine of the 14 gauges appear in that table. Seven agree with the portal within about 20 m.
- `PEL` differs by about 200 m and `CAN` by about 365 m. The cause is unknown. Record both differences in the research record; do not replace or correct the portal's positions.
- `BURA`, `GTC`, `LMA`, `THE` and `TIN` are not in the table. Their label rests on ACP's general statement and on the portal using the same fields for every station.

## Station details from the yearbook

Add river name and drainage area from Table 16 of the 2024 yearbook (PDF page 102, printed page 84) for the nine gauges it covers: `ALA`, `CAN`, `CDL`, `CHI`, `CHR`, `CNT`, `CQA`, `GRM` and `PEL`. Credit the yearbook as their source, separately from the portal. Leave both fields empty for the other five; do not fill them from portal folder names or other sources.

- The table is an image. Transcribe it carefully, have the transcription checked independently, and compare it with the drainage areas printed as text in the yearbook's station chapters. `ALA` has no chapter, so its value rests on the image alone.
- The yearbook lists Guarumal as `INE`; the portal uses `GRM`. Match it by name and position, and record the mapping.
- Omit the yearbook's elevations. It does not say what point on the station they measure, and users could mistake them for the gauge's zero level. Record them as withheld, with that reason.

## Series

Record every candidate series at the 14 gauges that falls within Step 1's scope: 63 in the lists retained by Step 1 (26 stage, 36 discharge, 1 water temperature). Use its exact `DisplayText` as the native identifier. Preserve accents, spaces and irregular spacing, as in `Stage.Telemetría_Bubbler 711@CQA` and `Stage.Telemetria_ Radar 4511@PEL`. Parallel sensors remain separate series.

[Step 3 (#1799)](https://github.com/RivRetrieve/RivRetrieve/issues/1799) establishes what each series means and decides which are admitted. Until then:

- use series names to select candidates, for example to leave out `Qmax_mensual`, but not to fill in facts. The quantity can come from the portal's `ParameterName`;
- leave units, statistics, time labelling, stage reference levels and other unestablished facts unknown. The product schema does not accept nulls for several of these; `de_pegelonline` shows a packaged product that uses the literal value `"unknown"`;
- treat the series and product part of the catalogue as provisional. Step 3 may remove series and rebuild the packaged files. That later work does not hold up completion of #1798.

Do not present the listed `StartTime` and `EndTime` as coverage. For example, `Discharge.Q15min@CHI` is listed from 2005 to 2026 but returned no rows for 2025-06-01 in an exploratory check.

## Evidence

Step 1 retained the location list, the series lists for the 14 gauges and `BAT`, and the yearbook in the private collection `pa_acp-access-2026-12-31-v1`. Reuse them. The ten-station check (including how `GAM`'s level is filed), the lake comparison and the empty `Discharge.Q15min@CHI` result were exploratory, and their responses are not retained evidence.

Capture and retain in `RivRetrieve/verification-evidence`:

- the series lists for the ten stations above, and whatever else is needed to support excluding the portal's remaining locations;
- `ALA`, `GAM` and `GAT` levels over a common period, enough to support or correct the statement about lake influence. These lake series are evidence only, not products;
- the checked Table 16 transcription, linked to the original yearbook.

Extend the existing research record, `research/pa-acp-source-access.md`, rather than starting another. Keep portal requests serial and at least 1 s apart, and keep to the 10 s crawl delay on `pancanal.com`. Do not contact ACP. Keep raw source files, receipts and private research out of public repositories, issues and pull requests.

If the retained evidence contradicts a settled decision here, such as ACP classing `ALA` as a lake gauge elsewhere, bring it to the maintainer rather than changing the scope.

## Registration

Register the provider as `CatalogueOnly` through its `plugin.py`, as `be_hic` did at this step, so that discovery and controlled verification include it. `LiveStages` waits for Step 5.

## Terms

Carry Step 1's position into the packaged catalogue: `license` stays `None`, ACP's Spanish terms are quoted verbatim from the retained recording, and a station-metadata notice excludes the packaged metadata from RivRetrieve's MIT licence. ACP publishes no citation request for data that Step 1 could find, so leave `citation` empty.

## Completion

#1798 is complete when:

- the format version 4 catalogue is built from verified retained inputs without network access, and rebuilding it gives the same result;
- the packaged catalogue contains exactly the 14 stations, with names, positions, coordinate labels and yearbook details as described above, each traceable to its source;
- `declarations/pa_acp/station_metadata.json` is published in `RivRetrieve/verification-evidence`, covering exposed and withheld fields;
- new evidence passes `archive validate`, and an independent `archive fetch` returns identical bytes;
- the required public checks and controlled catalogue verification pass, and their output shows that `pa_acp` was exercised rather than skipped, with any unavailable mandatory evidence reported as blocked;
- #1798 carries a short, disclosure-safe summary that names the provisional series part and gives later steps the `ALA`, `PEL` and `CAN` findings.

Builder structure, capture method and how provisional series are represented within the existing schemas are left to the implementing agent. Observation retrieval, `LiveStages` registration and the documentation page belong to later steps.
