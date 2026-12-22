# Spain (Catalonia): Agència Catalana de l'Aigua (`es_aca`)

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `es_aca` |
| Country | Spain (Catalonia) |
| Published by | Agència Catalana de l'Aigua (ACA) — Generalitat de Catalunya |
| Read from | Generalitat de Catalunya Socrata Open Data portal (`analisi.transparenciacatalunya.cat` views `hprm-xuw7`, `mmzz-keb8`, `9evs-b5nk`) and ACA OGC WFS (`sig.gencat.cat/ows/AIGUA/wfs` layer `AIGUA:AIGUA_XARXES_CONTROL_AUTO`) |
| Quantities | Daily mean (`P1D`, `mean`, `calendar_day`) river discharge (`Cabal riu`, `m³/s`) and stage (`Nivell riu`, `m`) from `hprm-xuw7`, plus unified 5-minute (`PT5M`, statistic and time zone unstated by ACA) discharge and stage from `mmzz-keb8` (1996–2009) + `9evs-b5nk` (2010–2019). Stage vertical reference and datum are unstated by ACA |
| Stations in the catalogue | 91 `EA*` river gauging stations across 310 empirical station-product pairs (catalogue-only stage; observation retrieval stages are planned in subsequent port steps) |
| Station metadata | Station name (`DESC_ESTACION`), plus extra WFS fields `DESC_CUENCA`, `DESC_SUBCUENCA`, `DESC_TERMINO_MUNICIPAL`, `DESC_TIPO_ESTACION`, and `Superfície de conca drenada` (unstated unit). Core `water_body_name`, `elevation_m`, and `drainage_area_km2` are null. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | `analisi.transparenciacatalunya.cat/robots.txt` declares `Crawl-delay: 1`. Inspect with `rr.policy("es_aca")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by publisher | Socrata views set `licenseId: "SEE_TERMS_OF_USE"` (no short licence identifier; `provider.license` is null). Reuse is governed by Generalitat de Catalunya *Avís legal* and *Llicència oberta d'ús d'informació – Catalunya* (Law 37/2007) with mandatory source attribution and no sublicensing |
| Agency documentation | [ACA](https://aca.gencat.cat/ca/inici), [Dades Obertes Llicències](https://web.gencat.cat/ca/generalitat/dades-indicadors/dades-obertes/llicencies), [Avís legal](https://web.gencat.cat/ca/avis-legal), [ACA WFS DescribeFeatureType](https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=DescribeFeatureType&VERSION=2.0.0&TYPENAMES=AIGUA:AIGUA_XARXES_CONTROL_AUTO) |

## Offline station discovery and metadata

`es_aca` currently ships a packaged Format v4 station catalogue supporting
offline discovery (`rr.find`, `rr.metadata`, `rr.metadata_fields`) without
contacting ACA. Live observation retrieval stages will be added in subsequent
port steps.

- **Scope:** Covers all 91 `EA*` river gauging stations in `hprm-xuw7`
  reconciled 1:1 with ACA OGC WFS `AIGUA:AIGUA_XARXES_CONTROL_AUTO` (both
  5-minute views `mmzz-keb8` and `9evs-b5nk` contain zero stations outside
  `hprm-xuw7`). Retains 20 composite `EA*_*` river-gauge codes verbatim, 3
  non-overlapping ACA-operated Riu de Siurana gauges (`EA041`, `EA111`,
  `EA112`), 2 `Qualitat Superficials` stations publishing river discharge/stage,
  and retired `EA072a`; excludes all `E<digits>` reservoir stations (`E01`–`E18`).
- **Products (`310` empirical station-product pairs):** `daily_discharge`
  (`88`), `daily_stage` (`89`), `5min_discharge` (`67`), and `5min_stage` (`66`).
- **Coordinates and CRS:** Canonical WFS `VALOR_UTM_X` / `VALOR_UTM_Y` in
  `EPSG:25831` (ETRS89 / UTM zone 31N) are reprojected to `EPSG:4326` on all 91
  stations.
- **Metadata caveats:** Neither Socrata nor WFS publishes a standalone river
  name or station elevation (`water_body_name` and `elevation_m` are null).
  Catchment drainage area (`Superfície de conca drenada`, populated on 90/91
  stations and null on `EA072a`) is retained as a provider-specific extra column
  with `source_unit=None` rather than promoted to core `drainage_area_km2`
  because WFS `COD_UNIDAD_MEDIDA` is null across all features and no official
  ACA/IDEC document explicitly declares `km²`.
- **Series identity, duplicates, outliers, and quality annotations:** Every
  published `codi_variable` is preserved as a distinct `SourceSeries`
  (`variant=codi_variable`) so parallel streams (such as main channel vs. fish
  ladder, canal total, or spillway) are never collapsed, while continuous `_BDX`
  5-minute series share one identity namespace across `mmzz-keb8` and
  `9evs-b5nk`. ACA emits exact duplicate rows in `hprm-xuw7` and co-published
  multi-revision (`NQ_REV0`/`NQ_REV1`) or differing-value duplicate timestamps
  in `9evs-b5nk`, as well as extreme raw outliers and negative local stages;
  RivRetrieve preserves every published row and finite value verbatim in source
  order without deduplicating, dropping, or ranking `nivell_qualitat` (exposed
  via declared observation annotation schema `es_aca.quality`).
