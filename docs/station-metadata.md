# Station metadata

`rr.metadata(selection)` returns one row per selected gauge in a fixed ten-column
shared core table containing station name, water-body name, coordinates and CRS,
gross drainage area in square kilometres, elevation in metres, and elevation datum.
Pass `extra=True` or specific column names to attach verbatim typed
provider-specific columns for a single provider, use
`rr.metadata_by_provider(selection, extra=...)` for multi-provider selections, and
inspect all declared fields, core mappings, dtypes, units, datums, and provenance
links with `rr.metadata_fields(target)`.

All three functions read packaged files offline without retrieving observations or
requiring archive credentials.

> **Field descriptions are non-authoritative summaries.** Any field description
> shown in `rr.metadata_fields()` or on this page is a plain-English convenience
> summary of official agency documentation, not an official agency definition.
> The linked agency documentation is authoritative. When an agency publishes no
> documentation for a field, RivRetrieve leaves its description unset rather than
> guessing.

```python
import rivretrieve as rr

selection = rr.find(provider="ca_eccc", quantity="discharge")
metadata = rr.metadata(selection)

print(metadata.columns)
# ['provider_id', 'station_id', 'station_name', 'water_body_name', 'latitude', 'longitude', 'crs', 'drainage_area_km2', 'elevation_m', 'elevation_datum']
```

Selections can span providers. Selecting several series at one gauge does not
repeat its metadata row. Metadata remains available for catalogue-only gauges and
for gauges excluded from observation admission or map display. A listed station
or metadata value does not guarantee observations for a quantity or period.

## Columns at a glance

`rr.metadata(selection)` returns one row per gauge, sorted by `provider_id` and
`station_id`, with these ten shared core columns in this order.

| Column | Polars dtype | What it holds |
| --- | --- | --- |
| `provider_id` | `String` | The provider the gauge belongs to, such as `usgs_nwis`. |
| `station_id` | `String` | The station identifier, kept as a string so leading zeros survive. |
| `station_name` | `String` | The single distinct nonblank supported station name, or null when absent or conflicting. |
| `water_body_name` | `String` | The single distinct nonblank supported water-body name, or null when absent or conflicting. |
| `latitude` | `Float64` | Latitude from the packaged station catalogue, unchanged. |
| `longitude` | `Float64` | Longitude from the packaged station catalogue, unchanged. |
| `crs` | `String` | The coordinate reference system of the coordinates, such as `EPSG:4326`, or `unknown` when unstated. |
| `drainage_area_km2` | `Float64` | Total or gross catchment drainage area converted to square kilometres (`km²`), or null when absent, unconvertible, or conflicting. |
| `elevation_m` | `Float64` | Station or gauge elevation converted to metres (`m`), or null when absent, unconvertible, or conflicting. |
| `elevation_datum` | `String` | Published vertical datum label or code associated with `elevation_m` (such as `NAVD88`), kept verbatim, or null when unstated. |

Every core column is present for every provider so multi-provider selections
concatenate cleanly into one table. Core values are scalar and harmonized only
where the source establishes an unambiguous meaning and convertible unit:

- `drainage_area_km2` accepts only total or gross catchment area with a known
  convertible unit. Sub-areas or transferred areas (such as Canada's
  `DRAINAGE_AREA_EFFECT`, USGS's `contrib_drain_area_va`, or Norway's
  `transferAreaIn` and `transferAreaOut`) and fields with unknown units stay out
  of the core column and remain verbatim in `extra=True`.
- `elevation_m` converts numeric or declaratively parsed source elevations with a
  known length unit to metres (`m`). Fields without an established unit (such as
  Colombia's `Altitud` or Brazil's `Altitude`) stay out of `elevation_m` and
  remain verbatim in `extra=True`.
- `elevation_datum` preserves the published datum string or code verbatim (for
  example `NAVD88`, `LN02`, `Ordnance Datum`, or `ND`), whether supplied by a
  native datum column or a documented provider declaration.
- When multiple fields map to the same core column at one gauge and carry
  conflicting nonblank values (or when a field is multi-valued or unparseable),
  the core scalar is null and the underlying verbatim fields remain accessible
  through `extra=True`.

## Extra columns and multi-provider queries

Pass `extra=True` to `rr.metadata(selection, extra=True)` on a single-provider
selection to append provider-specific columns in their verbatim native spelling
and Polars types. You can also select specific extra columns by name with
`extra="col"` or `extra=["col1", "col2"]`.

- **Lossless core copies are omitted from `extra=True`:** If a single source
  field maps 1:1 into a core column without type change, unit conversion, text
  parsing, or ambiguity (for example `ca_eccc` `DRAINAGE_AREA_GROSS` in `km2` or
  `STATION_NAME`), it is already represented verbatim in the core column and is
  omitted from `extra=True`. Non-core fields (such as `DRAINAGE_AREA_EFFECT`) and
  non-lossless source columns (such as string-encoded quantities, converted units,
  or multi-field candidates) are retained verbatim in `extra=True`.
- **Single-provider guard:** Passing `extra=True` or explicit column names on a
  selection spanning multiple providers raises `MultiProviderSelectionError`,
  because extra column schemas differ by agency. Use
  `rr.metadata_by_provider(selection)` (which defaults to `extra=True`) to retrieve
  a `dict[str, pl.DataFrame]` keyed by `provider_id`.

```python
multi = rr.pick(rr.find(quantity="discharge"), station=["05AA003", "07374000"])
core_multi = rr.metadata(multi)

print(core_multi.select("provider_id", "station_id", "drainage_area_km2").rows())
# [('ca_eccc', '05AA003', 1130.0), ('usgs_nwis', '07374000', 2915834.514497372)]

by_provider = rr.metadata_by_provider(multi)

print(sorted(by_provider))
# ['ca_eccc', 'usgs_nwis']
```

Verbatim extra columns use plain Polars scalar types (including `String`,
`Float64`, `Int64`, `Boolean`, `Date`, and naive `Datetime`) and single-level
`List(<scalar>)` for multi-valued fields. Requesting an unknown column name or a
column losslessly folded into core via `extra=...` raises `ValueError`.

## Fields by provider

Each agency names its metadata fields in its own way: `monitoring_location_name`
at USGS, `Estacao_Nome` at ANA, `libelle_station` at Hub'Eau. The overview table
shows the native field names behind each core role and any provider-specific extra
fields, in the source's own spelling, with the unit the source publishes where
established. A dash means the provider declares no field for that role.

<!-- fields-by-provider:start -->
| Provider | Station name | Water body | Drainage area | Elevation | Extra fields |
|---|---|---|---|---|---|
| [`ar_ina`](providers/ar_ina.md) | `nombre` | `rio` | — | — | — |
| [`at_ehyd`](providers/at_ehyd.md) | `messstelle`, `name` | `gewaesser`, `gewasser` | `orogr.Einzugsgebiet [km²]` (km²) | — | — |
| [`au_bom`](providers/au_bom.md) | `station_name` | — | — | — | — |
| [`ba_fhmzbih`](providers/ba_fhmzbih.md) | — | — | `metadata_CATCHMENT_SIZE` (km²) | — | — |
| [`be_wal`](providers/be_wal.md) | `station_name` | `river_name` | `CATCHMENT_SIZE` (km2) | — | — |
| [`bg_nimh`](providers/bg_nimh.md) | `station_name` | `river_name` | — | — | — |
| [`br_ana`](providers/br_ana.md) | `Estacao_Nome` | `Rio_Nome` | — | — | `Altitude`, `Area_Drenagem` |
| [`ca_eccc`](providers/ca_eccc.md) | `STATION_NAME` | — | `DRAINAGE_AREA_GROSS` (km2) | — | `DRAINAGE_AREA_EFFECT` (km2) |
| [`ch_foen`](providers/ch_foen.md) | `data-name`, `name` | `data-hydro-body`, `riverName` | `Catchment size` (km2) | `Station altitude` (m) | — |
| [`cl_dga`](providers/cl_dga.md) | `NOMBRE ESTACION` | — | — | `ALTITUD` (m) | — |
| [`co_ideam`](providers/co_ideam.md) | `Nombre` | `Corriente` | — | — | `Altitud` |
| [`cz_chmi`](providers/cz_chmi.md) | `STATION_NAME` | `STREAM_NAME` | `PLO_STA` (km²) | — | — |
| [`de_pegelonline`](providers/de_pegelonline.md) | `longname` | `water_longname` | — | `w_gauge_zero_value` (m) | `shortname`, `water_shortname` |
| [`dk_vanda`](providers/dk_vanda.md) | `name` | — | `catchmentAreaKm2` (km2) | — | — |
| [`ee_est`](providers/ee_est.md) | `nimi` | `veekogu_nimi` | `area` (km2) | — | — |
| [`fi_syke`](providers/fi_syke.md) | `Nimi` | `PaaVesalNimi`, `VesalNimi` | — | — | — |
| [`fr_hubeau`](providers/fr_hubeau.md) | `libelle_station` | `libelle_cours_eau`, `libelle_masse_eau` | `surface_bv` (km²) | `altitude_ref_alti_station` (m) | `altitude`, `altitude_site`, `code_systeme_alti_site`, `superficie_reelle`, `superficie_topo` |
| [`fr_hydroportail`](providers/fr_hydroportail.md) | — | — | — | — | — |
| [`ie_opw`](providers/ie_opw.md) | `station_name` | `WTO_OBJECT` | `CATCHMENT_SIZE` (km²) | — | — |
| [`is_imo`](providers/is_imo.md) | `station_name` | `river` | — | — | — |
| [`it_arpae`](providers/it_arpae.md) | `name` | `subbasin_name` | — | `height` (m) | — |
| [`it_bolzano`](providers/it_bolzano.md) | `NAME_I`, `NAME_IT` | — | — | `ALT`, `ELEVATION` (m) | — |
| [`it_piemonte`](providers/it_piemonte.md) | `station_name` | `water_body_name` | `drainage_area_km2` (km2) | `elevation_m` (m) | — |
| [`lt_lhmt`](providers/lt_lhmt.md) | `name` | `waterBody` | — | — | — |
| [`nl_rws`](providers/nl_rws.md) | `Naam` | — | — | — | — |
| [`no_nve`](providers/no_nve.md) | `stationName` | `lakeName`, `reservoirName`, `riverName` | `drainageBasinArea` (km2) | `masl` (m) | `drainageBasinAreaNorway`, `transferAreaIn`, `transferAreaOut` (km2) |
| [`pe_senamhi`](providers/pe_senamhi.md) | `name` | `waterBody` | — | `altitude` (m) | — |
| [`pl_imgw`](providers/pl_imgw.md) | — | — | `area` (square kilometre) | `gauge_altitude` (m) | — |
| [`si_arso`](providers/si_arso.md) | `Postaja`, `VODOMERNA POSTAJA`, `dropdown_postaja` | `VODOTOK`, `Vodotok`, `dropdown_vodotok` | `F (km2)`, `ZALEDJE - F (km2)` (km2) | — | — |
| [`th_thaiwater`](providers/th_thaiwater.md) | — | — | — | — | — |
| [`uk_nrfa`](providers/uk_nrfa.md) | `name` | `river` | `catchment-area` (km²) | `station-level` (m) | — |
| [`usgs_nwis`](providers/usgs_nwis.md) | `monitoring_location_name` | — | `drain_area_va` (sq mi) | `alt_va` (feet) | `contrib_drain_area_va` (sq mi) |
<!-- fields-by-provider:end -->

The overview table lists field names and units only. What a field means is defined
by the agency: Norway's `transferAreaIn` and `transferAreaOut` are not total
catchment areas, and elevation fields refer to different physical reference points.
See [Work with drainage areas, names, and missing values](#work-with-drainage-areas-names-and-missing-values)
and [Interpret elevations](#interpret-elevations).

### Field guides by provider

Expand a provider below to inspect every declared field, its shared core mapping,
whether it appears in `extra=True`, its Polars dtype, its published unit, datum,
and scope where applicable, a plain-English summary when documented by the agency,
and a link to the official agency documentation. The same table is available
offline in Python via `rr.metadata_fields("<provider_id>")`.

> **Note:** Summaries in the guides below are RivRetrieve convenience summaries of
> official agency documentation, not official agency definitions. Consult the
> linked agency documentation as the authoritative source. Fields without agency
> documentation are marked `Not documented`.

<!-- field-guides-by-provider:start -->
<details>
<summary><code>ar_ina</code> (2 fields)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `nombre` | `station_name` | No | `String` | Not documented | - |
| `rio` | `water_body_name` | No | `String` | Not documented | - |

</details>

<details>
<summary><code>at_ehyd</code> (6 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | Yes | `String` | - | `messstellen_owf` | Not documented | - |
| `gewaesser` | `water_body_name` | Yes | `String` | - | `messstellen_owf` | Not documented | - |
| `orogr.Einzugsgebiet [km²]` | `drainage_area_km2` | Yes | `String` | `km²` | `owf_stammdaten` | Not documented | - |
| `messstelle` | `station_name` | Yes | `String` | - | `pegel_aktuell` | Not documented | - |
| `gewasser` | `water_body_name` | Yes | `String` | - | `pegel_aktuell` | Not documented | - |
| `source_scopes` | - | Yes | `List(String)` | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>au_bom</code> (1 field)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `station_name` | `station_name` | No | `String` | Not documented | - |

</details>

<details>
<summary><code>ba_fhmzbih</code> (1 field)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `metadata_CATCHMENT_SIZE` | `drainage_area_km2` | Yes | `String` | `km²` | Not documented | - |

</details>

<details>
<summary><code>be_wal</code> (3 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `station_name` | `station_name` | No | `String` | - | `kiwis_station_list` | Not documented | - |
| `river_name` | `water_body_name` | No | `String` | - | `kiwis_station_list` | Not documented | - |
| `CATCHMENT_SIZE` | `drainage_area_km2` | No | `Float64` | `km2` | `kiwis_station_list` | Not documented | - |

</details>

<details>
<summary><code>bg_nimh</code> (2 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `station_name` | `station_name` | No | `String` | `registar_xmc_nimh_2025` | Not documented | - |
| `river_name` | `water_body_name` | No | `String` | `registar_xmc_nimh_2025` | Not documented | - |

</details>

<details>
<summary><code>br_ana</code> (4 fields)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `Area_Drenagem` | - | Yes | `String` | Not documented | - |
| `Altitude` | - | Yes | `String` | Not documented | - |
| `Estacao_Nome` | `station_name` | No | `String` | Not documented | - |
| `Rio_Nome` | `water_body_name` | No | `String` | Not documented | - |

</details>

<details>
<summary><code>ca_eccc</code> (3 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `DRAINAGE_AREA_GROSS` | `drainage_area_km2` | No | `Float64` | `km2` | Not documented | - |
| `DRAINAGE_AREA_EFFECT` | - | Yes | `Float64` | `km2` | Not documented | - |
| `STATION_NAME` | `station_name` | No | `String` | - | Not documented | - |

</details>

<details>
<summary><code>ch_foen</code> (7 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `data-name` | `station_name` | Yes | `String` | - | - | `station_directory` | Not documented | - |
| `data-hydro-body` | `water_body_name` | Yes | `String` | - | - | `station_directory` | Not documented | - |
| `Catchment size` | `drainage_area_km2` | Yes | `String` | `km2` | - | `station_page` | Not documented | - |
| `Station altitude` | `elevation_m` | Yes | `String` | `m` | `LN02` | `station_page` | Not documented | - |
| `name` | `station_name` | Yes | `String` | - | - | `station_api` | Not documented | - |
| `riverName` | `water_body_name` | Yes | `String` | - | - | `station_api` | Not documented | - |
| `source_scopes` | - | Yes | `List(String)` | - | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>cl_dga</code> (2 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `NOMBRE ESTACION` | `station_name` | No | `String` | - | `mapas2_historico` | Not documented | - |
| `ALTITUD` | `elevation_m` | Yes | `Int64` | `m` | `mapas2_historico` | Not documented | - |

</details>

<details>
<summary><code>co_ideam</code> (3 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `Nombre` | `station_name` | No | `String` | `catalogo_estaciones` | Not documented | - |
| `Corriente` | `water_body_name` | No | `String` | `catalogo_estaciones` | Not documented | - |
| `Altitud` | - | Yes | `String` | `catalogo_estaciones` | Not documented | - |

</details>

<details>
<summary><code>cz_chmi</code> (3 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `PLO_STA` | `drainage_area_km2` | No | `Float64` | `km²` | Not documented | - |
| `STATION_NAME` | `station_name` | No | `String` | - | Not documented | - |
| `STREAM_NAME` | `water_body_name` | No | `String` | - | Not documented | - |

</details>

<details>
<summary><code>de_pegelonline</code> (6 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `longname` | `station_name` | No | `String` | - | - | Not documented | - |
| `shortname` | - | Yes | `String` | - | - | Not documented | - |
| `water_longname` | `water_body_name` | No | `String` | - | - | Not documented | - |
| `water_shortname` | - | Yes | `String` | - | - | Not documented | - |
| `w_gauge_zero_value` | `elevation_m` | No | `Float64` | `m` | from `w_gauge_zero_unit` | Not documented | - |
| `w_gauge_zero_unit` | `elevation_datum` | No | `String` | - | - | Not documented | - |

</details>

<details>
<summary><code>dk_vanda</code> (2 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | No | `String` | - | `station_registry` | Not documented | - |
| `catchmentAreaKm2` | `drainage_area_km2` | No | `Float64` | `km2` | `station_registry` | Not documented | - |

</details>

<details>
<summary><code>ee_est</code> (3 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `nimi` | `station_name` | No | `String` | - | `f_seirejaamad_hj` | Not documented | - |
| `veekogu_nimi` | `water_body_name` | No | `String` | - | `f_seirejaamad_hj` | Not documented | - |
| `area` | `drainage_area_km2` | No | `Float64` | `km2` | `estmodel_stations` | Not documented | - |

</details>

<details>
<summary><code>fi_syke</code> (3 fields)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `Nimi` | `station_name` | No | `String` | Not documented | - |
| `VesalNimi` | `water_body_name` | Yes | `String` | Not documented | - |
| `PaaVesalNimi` | `water_body_name` | Yes | `String` | Not documented | - |

</details>

<details>
<summary><code>fr_hubeau</code> (15 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `hydrometrie/referentiel/stations.libelle_station` | `station_name` | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | Not documented | - |
| `hydrometrie/referentiel/stations.libelle_cours_eau` | `water_body_name` | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | Not documented | - |
| `altitude_ref_alti_station` | `elevation_m` | No | `Float64` | `m` | from `hydrometrie/referentiel/stations.code_systeme_alti_site` | `hydrometrie/referentiel/stations` | Not documented | - |
| `temperature/station.libelle_station` | `station_name` | Yes | `String` | - | - | `temperature/station` | Not documented | - |
| `temperature/station.libelle_cours_eau` | `water_body_name` | Yes | `String` | - | - | `temperature/station` | Not documented | - |
| `libelle_masse_eau` | `water_body_name` | Yes | `String` | - | - | `temperature/station` | Not documented | - |
| `altitude` | - | Yes | `Float64` | - | - | `temperature/station` | Not documented | - |
| `superficie_topo` | - | Yes | `Float64` | - | - | `temperature/station` | Not documented | - |
| `superficie_reelle` | - | Yes | `Float64` | - | - | `temperature/station` | Not documented | - |
| `altitude_site` | - | Yes | `Float64` | - | - | `hydrometrie/referentiel/sites` | Not documented | - |
| `hydrometrie/referentiel/sites.code_systeme_alti_site` | - | Yes | `Int64` | - | - | `hydrometrie/referentiel/sites` | Not documented | - |
| `surface_bv` | `drainage_area_km2` | No | `Float64` | `km²` | - | `hydrometrie/referentiel/sites` | Not documented | - |
| `hydrometrie/referentiel/sites.libelle_cours_eau` | `water_body_name` | Yes | `String` | - | - | `hydrometrie/referentiel/sites` | Not documented | - |
| `hydrometrie/referentiel/stations.code_systeme_alti_site` | `elevation_datum` | Yes | `Int64` | - | - | `hydrometrie/referentiel/stations` | Not documented | - |
| `source_scopes` | - | Yes | `List(String)` | - | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>fr_hydroportail</code> (0 fields)</summary>

No provider-specific station metadata fields are declared in the packaged catalogue. Core geometry (`latitude`, `longitude`, `crs`) comes from the station catalogue; other shared core metadata columns are null.

</details>

<details>
<summary><code>ie_opw</code> (3 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `station_name` | `station_name` | No | `String` | - | `hydro_stations` | Not documented | - |
| `WTO_OBJECT` | `water_body_name` | No | `String` | - | `hydro_stations` | Not documented | - |
| `CATCHMENT_SIZE` | `drainage_area_km2` | Yes | `String` | `km²` | `hydro_stations` | Not documented | - |

</details>

<details>
<summary><code>it_arpae</code> (3 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | No | `String` | - | `arpae_station_registry` | Not documented | - |
| `subbasin_name` | `water_body_name` | No | `String` | - | `arpae_station_registry` | Not documented | - |
| `height` | `elevation_m` | No | `Float64` | `m` | `arpae_station_registry` | Not documented | - |

</details>

<details>
<summary><code>it_bolzano</code> (4 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `NAME_I` | `station_name` | Yes | `String` | - | `v1_stations` | Not documented | - |
| `NAME_IT` | `station_name` | Yes | `String` | - | `wfs_gauging_stations` | Not documented | - |
| `ALT` | `elevation_m` | Yes | `Float64` | `m` | `v1_stations` | Not documented | - |
| `ELEVATION` | `elevation_m` | Yes | `Float64` | `m` | `wfs_gauging_stations` | Not documented | - |

</details>

<details>
<summary><code>it_piemonte</code> (4 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `station_name` | `station_name` | No | `String` | - | `arpa_piemonte_hydro_registry` | Not documented | - |
| `water_body_name` | `water_body_name` | No | `String` | - | `arpa_piemonte_hydro_registry` | Not documented | - |
| `elevation_m` | `elevation_m` | No | `Float64` | `m` | `arpa_piemonte_hydro_registry` | Not documented | - |
| `drainage_area_km2` | `drainage_area_km2` | No | `Float64` | `km2` | `arpa_piemonte_hydro_registry` | Not documented | - |

</details>

<details>
<summary><code>lt_lhmt</code> (2 fields)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | No | `String` | Not documented | - |
| `waterBody` | `water_body_name` | No | `String` | Not documented | - |

</details>

<details>
<summary><code>nl_rws</code> (1 field)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `Naam` | `station_name` | No | `String` | Not documented | - |

</details>

<details>
<summary><code>no_nve</code> (9 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `drainageBasinArea` | `drainage_area_km2` | No | `Float64` | `km2` | Not documented | - |
| `drainageBasinAreaNorway` | - | Yes | `Float64` | `km2` | Not documented | - |
| `stationName` | `station_name` | No | `String` | - | Not documented | - |
| `riverName` | `water_body_name` | Yes | `String` | - | Not documented | - |
| `lakeName` | `water_body_name` | Yes | `String` | - | Not documented | - |
| `reservoirName` | `water_body_name` | Yes | `String` | - | Not documented | - |
| `transferAreaIn` | - | Yes | `Float64` | `km2` | Not documented | - |
| `transferAreaOut` | - | Yes | `Float64` | `km2` | Not documented | - |
| `masl` | `elevation_m` | Yes | `Int64` | `m` | Not documented | - |

</details>

<details>
<summary><code>pe_senamhi</code> (3 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | No | `String` | - | `station_registry` | Not documented | - |
| `waterBody` | `water_body_name` | No | `String` | - | `phisis_detail` | Not documented | - |
| `altitude` | `elevation_m` | No | `Float64` | `m` | `station_registry` | Not documented | - |

</details>

<details>
<summary><code>pl_imgw</code> (3 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `area` | `drainage_area_km2` | No | `Float64` | `square kilometre` | - | Not documented | - |
| `gauge_altitude` | `elevation_m` | Yes | `String` | `m` | from `Vertical reference system` | Not documented | - |
| `Vertical reference system` | `elevation_datum` | No | `String` | - | - | Not documented | - |

</details>

<details>
<summary><code>si_arso</code> (9 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `VODOMERNA POSTAJA` | `station_name` | Yes | `String` | - | `spisek_vodomernih_postaj` | Not documented | - |
| `VODOTOK` | `water_body_name` | Yes | `String` | - | `spisek_vodomernih_postaj` | Not documented | - |
| `ZALEDJE - F (km2)` | `drainage_area_km2` | Yes | `Float64` | `km2` | `spisek_vodomernih_postaj` | Not documented | - |
| `Postaja` | `station_name` | Yes | `String` | - | `q_obdobne_stat` | Not documented | - |
| `Vodotok` | `water_body_name` | Yes | `String` | - | `q_obdobne_stat` | Not documented | - |
| `F (km2)` | `drainage_area_km2` | Yes | `Float64` | `km2` | `q_obdobne_stat` | Not documented | - |
| `dropdown_postaja` | `station_name` | Yes | `String` | - | `pov_arhiv_dropdown` | Not documented | - |
| `dropdown_vodotok` | `water_body_name` | Yes | `String` | - | `pov_arhiv_dropdown` | Not documented | - |
| `source_scopes` | - | Yes | `List(String)` | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>th_thaiwater</code> (0 fields)</summary>

No provider-specific station metadata fields are declared in the packaged catalogue. Core geometry (`latitude`, `longitude`, `crs`) comes from the station catalogue; other shared core metadata columns are null.

</details>

<details>
<summary><code>uk_nrfa</code> (5 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | No | `String` | - | - | Not documented | - |
| `river` | `water_body_name` | No | `String` | - | - | Not documented | - |
| `catchment-area` | `drainage_area_km2` | No | `Float64` | `km²` | - | Not documented | - |
| `station-level` | `elevation_m` | No | `Float64` | `m` | from `station_altitude_datum` | Not documented | - |
| `station_altitude_datum` | `elevation_datum` | No | `String` | - | - | Not documented | - |

</details>

<details>
<summary><code>usgs_nwis</code> (6 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `monitoring_location_name` | `station_name` | No | `String` | - | - | `monitoring_locations` | Not documented | - |
| `drain_area_va` | `drainage_area_km2` | Yes | `String` | `sq mi` | - | `legacy_sitefile` | Not documented | - |
| `contrib_drain_area_va` | - | Yes | `String` | `sq mi` | - | `legacy_sitefile` | Not documented | - |
| `alt_va` | `elevation_m` | Yes | `String` | `feet` | from `alt_datum_cd` | `legacy_sitefile_usgs` | Not documented | - |
| `alt_datum_cd` | `elevation_datum` | No | `String` | - | - | `legacy_sitefile_usgs` | Not documented | - |
| `source_scopes` | - | Yes | `List(String)` | - | - | - | Source scopes containing this station record. | - |

</details>
<!-- field-guides-by-provider:end -->

## Work with drainage areas, names, and missing values

### Drainage areas

Area fields can describe different parts of a catchment. Norway's `transferAreaIn`
and `transferAreaOut` describe transferred catchment portions rather than total
drainage area, and Canada separates gross and effective drainage area. In `ca_eccc`,
`DRAINAGE_AREA_GROSS` populates core `drainage_area_km2` directly in `km2` while
`DRAINAGE_AREA_EFFECT` stays in `extra=True`:

```python
import polars as pl

canada = rr.find(provider="ca_eccc", station="05AA003", quantity="discharge")
canada_extra = rr.metadata(canada, extra=True)
row = canada_extra.row(0, named=True)

print(row["drainage_area_km2"], row["DRAINAGE_AREA_EFFECT"])
# 1130.0 1129.0
```

Inspect `rr.metadata_fields("ca_eccc")` to see which native column maps into
core, which columns appear in `extra=True`, and each field's native dtype and unit:

```python
fields = rr.metadata_fields("ca_eccc")
areas = fields.filter(pl.col("column").is_in(["DRAINAGE_AREA_GROSS", "DRAINAGE_AREA_EFFECT"]))

for entry in areas.select("column", "core_column", "in_extra", "dtype", "source_unit").iter_rows():
    print(entry)
# ('DRAINAGE_AREA_GROSS', 'drainage_area_km2', False, 'Float64', 'km2')
# ('DRAINAGE_AREA_EFFECT', None, True, 'Float64', 'km2')
```

When an agency publishes a quantity as formatted text with an inline unit or
locale-specific decimal separator (such as Bosnia's `metadata_CATCHMENT_SIZE` or
Austria's `orogr.Einzugsgebiet [km²]`), RivRetrieve parses recognised numeric
values into core `drainage_area_km2` (`Float64`) while preserving the original
source string verbatim in `extra=True`. Unparseable strings, blanks, and
placeholders leave the core numeric column null while remaining visible verbatim
in the extra column:

```python
bosnia = rr.find(provider="ba_fhmzbih", station="2010")
area = rr.metadata(bosnia, extra=True).row(0, named=True)

print(area["drainage_area_km2"], repr(area["metadata_CATCHMENT_SIZE"]))
# 1088.0 '1088.00 km²'
```

### Water-body names

When a provider publishes several water-body fields (such as Norway's `lakeName`,
`reservoirName`, and `riverName`), core `water_body_name` holds the single
distinct nonblank name if all populated fields agree, and becomes null when
distinct nonblank names disagree. Every native column stays separate and verbatim
in `extra=True`, including empty strings and original capitalization:

```python
norway = rr.find(provider="no_nve")
water = rr.metadata(rr.pick(norway, station=["1.198.0", "16.24.0"]), extra=True)

for entry in water.select(
    "station_id", "water_body_name", "lakeName", "reservoirName", "riverName"
).iter_rows():
    print(entry)
# ('1.198.0', 'Riserelva', '', '', 'Riserelva')
# ('16.24.0', None, 'Mår', 'MÅRVATN', 'Mår')
```

At station `1.198.0`, only `riverName` is nonblank, so core `water_body_name` is
`'Riserelva'`. At station `16.24.0`, `lakeName` (`'Mår'`) and `reservoirName`
(`'MÅRVATN'`) differ, so core `water_body_name` is `None` and all three native
columns remain available in `extra=True`.

### Missing fields, null values, and sub-source absence

RivRetrieve keeps three kinds of absence distinct:

- **Provider does not expose a concept:** The provider declares no field for that
  concept in `rr.metadata_fields("<provider>")`. Its core column (such as
  `water_body_name` at `ca_eccc`) is null across all rows, and no corresponding
  extra column exists in the schema.
- **Field is exposed, but the source value is null:** The column is present in
  `rr.metadata_fields("<provider>")` and `extra=True`, and the individual gauge
  row holds `None`.
- **Gauge is absent from a sub-source on a multi-scope provider:** Multi-source
  providers whose sub-sources cover partial station sets include a `source_scopes`
  column (`List(String)`) in `extra=True` listing which source scopes contributed
  records for each gauge. A null extra column at a gauge whose `source_scopes`
  omits that column's `source_scope` indicates sub-source absence rather than a
  published null value inside that sub-source.

At Canadian station `05AA003`, `ca_eccc` exposes no water-body field, so core
`water_body_name` is `None`. At Norwegian station `16.28.0`, `no_nve` exposes
four area columns, and the source reports null for all of them:

```python
print(row["water_body_name"])
# None

missing_areas = rr.metadata(rr.pick(norway, station="16.28.0"), extra=True).row(0, named=True)

print(missing_areas["drainage_area_km2"])
# None

print(
    missing_areas["drainageBasinAreaNorway"],
    missing_areas["transferAreaIn"],
    missing_areas["transferAreaOut"],
)
# None None None
```

Neither case means zero or establishes that an agency publishes no metadata
elsewhere. Available fields depend on source meaning, retained evidence, and
publication permission.

## Interpret elevations

Core `elevation_m` converts recognised elevations with an established length unit
to metres (`Float64`), while `extra=True` preserves the verbatim native source
column whenever conversion, text parsing, or multi-field merging occurred.

For USGS `alt_va`, core `elevation_m` parses padded numeric strings from feet to
metres and pairs them with `elevation_datum` (from `alt_datum_cd`), while
`extra=True` retains the raw padded string in `alt_va`:

```python
usgs = rr.find(provider="usgs_nwis", station="07374000")
elevation = rr.metadata(usgs, extra=True).row(0, named=True)

print(elevation["elevation_m"], elevation["elevation_datum"])
# 0.0 NAVD88

print(repr(elevation["alt_va"]))
# ' 0.00'
```

Parsing `alt_va` into `elevation_m` does not assess whether zero is plausible or
change the elevation's physical reference point, unit, or datum.

Switzerland's FOEN publishes station altitude as text with an inline unit
(`m a.s.l.`) and documents the `LN02` datum. Core `elevation_m` parses the numeric
value in metres and attaches `elevation_datum="LN02"`, while `extra=True` retains
the original string in `Station altitude`:

```python
swiss = rr.find(provider="ch_foen", station="2004")
altitude = rr.metadata(swiss, extra=True).row(0, named=True)

print(altitude["elevation_m"], altitude["elevation_datum"])
# 432.0 LN02

print(repr(altitude["Station altitude"]))
# '432 m a.s.l.'
```

`LN02` describes this station altitude; it does not establish a named datum for
water-level observations.

Elevations can describe different physical reference points. Station altitude
can locate the station, ground level can describe the ground surface, and gauge
zero is the reference level from which a gauge measures water level. The agency's
field definition determines the meaning. Some definitions remain broader, such as
USGS's gage or land-surface altitude wording.

RivRetrieve does not choose a reference point, shift vertical datums, or remove
implausible values. A published datum code remains a code and is not replaced by
an expanded label. A datum defined in official source documentation can be
attached without a separate native datum column. A standalone water-level datum
does not create an elevation value.

Fields can refer to different source snapshots or physical points. Station
metadata does not establish which reference level applies to historical water-level
observations. Do not compute water-surface elevation by adding a water level to an
arbitrary elevation entry.

## Inspect field definitions, scopes, and provenance

`rr.metadata_fields(target)` returns the offline field guide for a selection, a
single provider identifier string, or all built-in providers (`target=None`). It
replaces per-row attribute inspection with a 14-column schema-level table:

| Column | Polars dtype | Meaning |
| --- | --- | --- |
| `provider_id` | `String` | Provider identifier. |
| `column` | `String` | Column name in `rr.metadata(..., extra=True)` (or source name when folded losslessly into core). Qualified as `<source_scope>.<source_field>` when scopes collide. |
| `source_field` | `String` | Exact native field name in the source. |
| `core_column` | `String` | Shared core column populated by this field, or null for provider-specific extra fields. |
| `in_extra` | `Boolean` | Whether `column` is included when `extra=True`. |
| `dtype` | `String` | Canonical Polars dtype string of the native column (such as `String`, `Float64`, `Int64`, `Date`, `Datetime`, or `List(String)`). |
| `source_unit` | `String` | Published unit verbatim, or null when absent or unknown. |
| `datum` | `String` | Documented constant datum label for an elevation field, or null. |
| `datum_column` | `String` | Native datum column paired with an elevation field, or null. |
| `source_scope` | `String` | Source endpoint or table scope where declared, or null. |
| `support_fact` | `String` | Provenance fact name in `provenance_facts.parquet` (`metadata.<source_field>`, `metadata.<source_scope>.<source_field>`, or the owning elevation field's `.datum` fact for native `elevation_datum` rows), or null for synthesized `source_scopes`. |
| `datum_support_fact` | `String` | Provenance fact name supporting the datum association (`.datum` suffix), or null. |
| `description` | `String` | Plain-English convenience summary of official agency documentation, or null when undocumented. |
| `reference_url` | `String` | Authoritative official agency documentation URL, or null when none is linked. |

When one provider collects metadata from several source scopes that reuse the
same field name (for example Hub'Eau's hydrometry station, hydrometry site, and
temperature station endpoints all publish `libelle_cours_eau`), RivRetrieve
qualifies the colliding extra columns as `<source_scope>.<source_field>` and
records the contributing scopes per gauge in `source_scopes`:

```python
french = rr.find(provider="fr_hubeau", station="1011000101")
french_extra = rr.metadata(french, extra=True)

print(french_extra["hydrometrie/referentiel/sites.libelle_cours_eau"].item())
# Grande Rivière à Goyaves

print(french_extra["source_scopes"].item().to_list())
# ['hydrometrie/referentiel/sites', 'hydrometrie/referentiel/stations']
```

Use `rr.metadata_fields("fr_hubeau")` to trace any column back to its native
field name, scope, and Profile 3 provenance fact:

```python
french_fields = rr.metadata_fields("fr_hubeau").filter(
    pl.col("column") == "hydrometrie/referentiel/sites.libelle_cours_eau"
)

print(french_fields.select("source_scope", "source_field", "support_fact").rows())
# [('hydrometrie/referentiel/sites', 'libelle_cours_eau', 'metadata.hydrometrie/referentiel/sites.libelle_cours_eau')]
```

Empty selections passed to `rr.metadata`, `rr.metadata_by_provider`, and
`rr.metadata_fields` preserve their documented return shapes (empty core frame,
empty dict, and empty 14-column field-guide frame). Missing or invalid packaged
metadata raises `FatalContractError`.

## Data rights

Each provider's catalogue carries approved metadata and evidence. Support facts
connect values, definitions, and datum associations to their adopted inputs
without exposing archived source bodies. Rebuilds require verified inputs and
reviewed mappings; see the [evidence guide](maintenance/evidence.md).

Packaged metadata remains subject to the source provider's terms. RivRetrieve's
MIT licence applies to its code. Follow the attribution and reuse conditions on
the [provider pages](README.md#providers). `rr.describe(provider)` reads the
packaged catalogue descriptor offline; metadata notices appear in its
`station_metadata` record set.

- [DGA/MOP's terms](providers/cl_dga.md#terms-and-citation) authorize non-commercial
  reproduction with clear source attribution, require written permission for
  promotional materials or other media, and leave dataset-specific open
  licensing unestablished.
- [IDEAM's terms](providers/co_ideam.md#terms-and-citation) require source attribution
  to IDEAM and apply CC BY-SA 4.0. Adaptations must follow the licence's share-alike conditions.
- [Keskkonnaagentuur's terms](providers/ee_est.md#terms-and-citation) apply CC BY 4.0 and
  require source attribution under Section 13(4) of Estonia's Environmental Monitoring Act
  (*Keskkonnaseire seadus* § 13(4)).
- [OPW's terms](providers/ie_opw.md#terms-and-citation) apply CC BY 4.0 and require
  attribution to the Office of Public Works (`source http://waterlevel.ie/hydro-data/ - provided by the Office of Public Works.`).
- [IMO's terms](providers/is_imo.md#terms-and-citation) apply CC BY 4.0 (Icelandic Act No.
  45/2018) and require citing the Icelandic Meteorological Office, the dataset name, and
  the licence terms.
- [ARPAE-SIMC's terms](providers/it_arpae.md#terms-and-citation) apply CC BY 4.0 and require
  attribution to `Arpae Emilia-Romagna` (`https://www.arpae.it/`), a link to the licence,
  and indication if modifications were made.
- [Arpa Piemonte's terms](providers/it_piemonte.md#terms-and-citation) apply CC BY 4.0 and
  require attribution (`Fonte: Arpa Piemonte - www.arpa.piemonte.it`, and
  `Arpa Piemonte - Geoportale` for FLORA/RESBA).
- [LHMT's terms](providers/lt_lhmt.md#terms-and-citation) require source attribution
  and apply CC BY-SA 4.0 unless stated otherwise. Adaptations must follow the licence's share-alike conditions.
- [SPW Hydrométrie's terms](providers/be_wal.md#terms-and-citation) require attribution
  (`Sources des données : Service public de Wallonie` or `Sources des données : SPW`),
  permit free end-user download without credentials, and require SPW authorization for
  third-party redistribution or commercial diffusion.

See the [API reference](reference.md#metadata) for the function contracts of
`metadata`, `metadata_by_provider`, and `metadata_fields`.
