# Italy (Tuscany): Regione Toscana SIR (`it_sir`)

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `it_sir` |
| Country | Italy (Tuscany) |
| Published by | Settore Idrologico e Geologico Regionale (SIR) — Regione Toscana |
| Read from | Official SIR historical archive (`www.sir.toscana.it/open_layers/ajax_stations.php`, `archivio/`) and GeoServer OGC WFS (`geo.sir.toscana.it/geoserver/geo/ows`) |
| Quantities | Daily mean discharge (`discharge_daily` / `idro_p`, `P1D`, `mean`, `mc/s` → `m3/s`), daily mean stage (`stage_daily` / `idro_l`, `P1D`, `mean`, `m`, gauge zero), and historical daily stage (`stage_daily_historical` / `idro_h12`, `P1D`, `m`, gauge zero; statistic and temporal support source-silent). River day boundary, time zone, and vertical datum remain source-silent; per-row `Tipo Dato` flags are declared in the `it_sir.quality` observation schema |
| Stations in the catalogue | 223 river stations across 370 station-product pairs (catalogue-only stage; observation retrieval stages are planned in subsequent port steps) |
| Station metadata | Station name, water body (`fiume`), elevation (`quota`, m above sea level with `0.0` sentinels masked), drainage area (`sup_kmq`, km²), plus `zero_idrometrico` (m), `comune`, `provincia`, `gc`, and `zona`. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit. Inspect with `rr.policy("it_sir")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by SIR | `Creative Commons Attribuzione-CondividiAlloStessoModo 4.0 Internazionale (CC BY-SA 4.0)`; attribution example: *Settore Idrologico e Geologico Regionale (SIR) - Regione Toscana. Dati distribuiti con licenza Creative Commons CC BY-SA 4.0.* |
| Agency documentation | [SIR Consistenza Rete](https://www.sir.toscana.it/consistenza-rete), [SIR Strati GIS](https://www.sir.toscana.it/strati-gis), [SIR Licenze](https://www.sir.toscana.it/licenze), [OpenToscana Zone Allerta CFR](https://dati.toscana.it/dataset/zone-allerta-395) |

## Offline station discovery and metadata

`it_sir` currently ships a packaged Format v4 station catalogue supporting
offline discovery (`rr.find`, `rr.metadata`, `rr.metadata_fields`) without
contacting SIR. Live observation retrieval stages will be added in subsequent
port steps.

- **Scope:** Includes 223 SIR-managed (`REG-TOS` + `SIM-PI`) river stations
  with historical archives (`hysto=1`: 194 *Automatiche SIR* and 29
  *Tradizionali*), covering three directly downloadable daily archive products:
  `discharge_daily` (`idro_p`, 119 stations), `stage_daily` (`idro_l`, 203
  stations), and `stage_daily_historical` (`idro_h12`, 48 stations). Five
  `hysto=1` stations return an empty archive descriptor with zero listed
  products and remain discoverable in `stations.parquet`. Partner-managed
  stations (41), `hysto=0` stations (28), marine/harbour/lagoon/lake/karst-cave
  gauges (12 `hysto=1` plus 4 WFS-only Orbetello Lagoon gauges), and
  form/CAPTCHA-gated 15-minute stage (`idro_l_15`) are excluded.
- **Coordinates and CRS:** 176 stations present in GeoServer WFS
  `geo:cf_idrometri` are reprojected from `EPSG:3003` to `EPSG:4326`; the
  remaining 47 stations use WGS84 coordinates from `ajax_stations.php`. Three
  traditional stations carrying exact `(43.0, 11.0)` placeholders
  (`TOS10004750`, `TOS10005700`, `TOS10005710`) are masked to `null`
  coordinates with `crs="unknown"`.
- **Elevation, drainage area, and extras:** `quota` (`elevation_m`, unit `m`)
  masks 61 missing-elevation `0.0` sentinels to `null` while preserving genuine
  negative coastal-plain elevations (e.g., `-0.23 m` at `TOS02004369` Bocca di
  Serchio); no vertical datum beyond generic `slm` is stated. `sup_kmq`
  (`drainage_area_km2`, unit `km2`) joins `geo:cf_bacini_sottesi_2022` strictly
  verbatim on `id_stazion == station_id` (157/223 stations), leaving the
  upstream typo `TO001004731` for `TOS01004731` (Ponte di Scandicci) unmapped.
- **Terms and attribution:** Published under
  `Creative Commons Attribuzione-CondividiAlloStessoModo 4.0 Internazionale (CC BY-SA 4.0)`
  per `https://www.sir.toscana.it/licenze`. Attribute SIR — Regione Toscana,
  link the licence, indicate any modifications, and share derivatives under
  CC BY-SA 4.0.
