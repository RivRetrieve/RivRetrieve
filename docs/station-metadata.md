---
description: "Offline station metadata in RivRetrieve: coordinates, drainage area, elevation, provider-specific extra fields, units, datums, and data rights."
---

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
| `provider_id` | `String` | The provider the gauge belongs to, such as `us_usgs`. |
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
  `DRAINAGE_AREA_EFFECT`, USGS's `contributing_drainage_area`, or Norway's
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
selection to append a curated subset of each agency's published station metadata
in verbatim native spelling and Polars types. Curated extra columns focus on
station-and-basin discovery facts: identifiers, status, operating authorities,
administrative units, hydrological basin hierarchy, gauge-datum context, and
basin-area or regulation descriptors. RivRetrieve withholds redundant projected
coordinates, internal system timestamps, raw URIs, unverified units or datums,
bulk catchment-characterisation tables (such as hypsometry percentiles,
land-cover classes, geology, or climate normals), statistical flow summaries
(such as flood-frequency quantiles or long-term runoff averages), and fields
outside each provider's publication scope. You can also select specific extra
columns by name with `extra="col"` or `extra=["col1", "col2"]`.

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
# [('ca_eccc', '05AA003', 1130.0), ('us_usgs', '07374000', 2915834.514497372)]

by_provider = rr.metadata_by_provider(multi)

print(sorted(by_provider))
# ['ca_eccc', 'us_usgs']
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
| [`ar_ina`](providers/ar_ina.md) | `nombre` | `rio` | — | — | `abreviatura`, `automatica`, `habilitar`, `id_externo`, `localidad`, `pais`, `propietario`, `provincia`, `tabla`, `tipo` |
| [`ar_snih`](providers/ar_snih.md) | `Descripcion` | `Rio` | `Area` (km²) | `Cota` (m) | `AfluenteDe`, `Alta`, `Baja`, `Cuenca`, `Departamento`, `Descripcion`, `Lugar`, `MesHidrologico`, `Nombre`, `Poblado`, `Provincia`, `Red`, `Sistema`, `Subcuenca`, `Tipo`, `Transmision` |
| [`at_ehyd`](providers/at_ehyd.md) | `messstelle`, `name` | `gewaesser`, `gewasser` | `orogr.Einzugsgebiet [km²]` (km²) | — | `aufgelassen`, `dienststelle`, `errichtet`, `hd`, `messstellenart` |
| [`au_bom`](providers/au_bom.md) | `station_name` | — | — | — | `DATA_OWNER`, `DATA_OWNER_NAME`, `REGULATION_NAME`, `WDTF_REGULATION`, `site_no`, `station_georefsystem`, `station_longname` |
| [`ba_fhmzbih`](providers/ba_fhmzbih.md) | `metadata_station_name` | `metadata_river_name` | `metadata_CATCHMENT_SIZE` (km²) | — | `metadata_catchment_name`, `metadata_site_no` |
| [`be_hic`](providers/be_hic.md) | `station_name` | `river_name` | — | — | `Normaalpeil_H`, `Portal_Bekken`, `Portal_Rivier`, `Portal_StationType`, `Stationsnaam_voor_migratie`, `Stationsnummer_voor_migratie`, `TidalReferenceStation`, `TidalTimeDifferenceHW`, `TidalTimeDifferenceLW`, `dataowner`, `dataprovider`, `object_type`, `site_name`, `site_no`, `station_gauge_datum`, `station_gauge_datum_postfix`, `station_timezone` |
| [`be_vmm`](providers/be_vmm.md) | `station_name` | `river_name` | `CATCHMENT_SIZE` (km2) | — | `Portal_Bekken`, `STA_TOWN`, `WTO_OBJECT`, `dataowner`, `dataprovider`, `object_type`, `river_code`, `site_name`, `site_no`, `station_gauge_datum`, `station_gauge_datum_unit`, `station_georefsystem`, `station_longname`, `station_status` |
| [`be_wal`](providers/be_wal.md) | `station_name` | `river_name` | `CATCHMENT_SIZE` (km2) | — | `ADMINISTRATEUR`, `BASSIN_GESTION_WEB`, `BV_DCE`, `CATEGORIE_COURS_DEAU`, `COMMUNE_LOCALITE`, `DISTHYDRO`, `ISIN_COMMUNE`, `PAYS`, `PROVINCE`, `REGION`, `RESEAUX`, `STABILITE_JAUGE`, `STATEL`, `STA_PUBINT`, `TYPE_STATION`, `object_type`, `river_code`, `site_name`, `site_no`, `station_longname`, `station_status`, `station_timezone` |
| [`bg_nimh`](providers/bg_nimh.md) | `пункт` | `река` | — | — | `БАСЕЙН`, `водно тяло`, `стар № ХМС`, `честота (воден стоеж)` |
| [`br_ana`](providers/br_ana.md) | `Estacao_Nome` | `Rio_Nome` | — | — | `Altitude`, `Area_Drenagem`, `Bacia_Nome`, `Codigo_Adicional`, `Municipio_Codigo`, `Municipio_Nome`, `Operadora_Codigo`, `Operadora_Sigla`, `Operando`, `Responsavel_Codigo`, `Responsavel_Sigla`, `Rio_Codigo`, `Sub_Bacia_Codigo`, `Sub_Bacia_Nome`, `Tipo_Estacao_Desc_Liquida`, `Tipo_Estacao_Escala`, `Tipo_Estacao_Qual_Agua`, `Tipo_Estacao_Registrador_Nivel`, `Tipo_Estacao_Sedimentos`, `Tipo_Estacao_Telemetrica`, `Tipo_Rede_Basica`, `Tipo_Rede_Captacao`, `Tipo_Rede_Classe_Vazao`, `Tipo_Rede_Curso_Dagua`, `Tipo_Rede_Energetica`, `Tipo_Rede_Estrategica`, `Tipo_Rede_Navegacao`, `Tipo_Rede_Qual_Agua`, `Tipo_Rede_Sedimentos`, `UF_Estacao`, `UF_Nome_Estacao`, `codigobacia` |
| [`ca_eccc`](providers/ca_eccc.md) | `STATION_NAME` | — | `DRAINAGE_AREA_GROSS` (km2) | — | `CONTRIBUTOR_EN`, `CONTRIBUTOR_FR`, `PROV_TERR_STATE_LOC`, `REAL_TIME`, `RHBN`, `STATUS_EN`, `STATUS_FR`, `VERTICAL_DATUM`; `DRAINAGE_AREA_EFFECT` (km2) |
| [`ch_foen`](providers/ch_foen.md) | `data-name`, `name` | `data-hydro-body`, `riverName` | `Catchment size` (km2) | `Station altitude`, `elevation` (m) | `Glacial area` (%); `Mean catchment altitude` (m); `adminLevel`, `adminName`, `catchmentName`, `coverageFrom`, `coverageTo`, `status` |
| [`cl_dga`](providers/cl_dga.md) | `NOMBRE ESTACION` | — | — | `ALTITUD` (m) | `COD_REGION`, `COMUNA`, `Cuenca`, `Fecha Instalación`, `Provincia`, `REGION`, `SubCuenca`, `SubSubCuenca`, `Tipo de Estación`, `estado_estacion` |
| [`co_ideam`](providers/co_ideam.md) | `Nombre` | `Corriente` | — | — | `Altitud`, `Area_Hidrografica`, `Area_Operativa`, `Categoria`, `Departamento`, `Entidad`, `Estado`, `Fecha_instalacion`, `Fecha_suspension`, `Municipio`, `Red`, `Subred`, `Subzona_Hidrografica`, `Tecnologia`, `Zona_Hidrografica` |
| [`cz_chmi`](providers/cz_chmi.md) | `STATION_NAME` | `STREAM_NAME` | `PLO_STA` (km²) | — | `DBC`, `HLGP4` |
| [`de_bayern`](providers/de_bayern.md) | `n` | `g` | `Einzugsgebiet` (km2) | `gauge_zero_m` (m) | `Beobachtet seit`, `Betreiber`, `Gemeinde`, `Landkreis`; `Flusskilometer` (km); `Geländehöhe`, `Pegelnullpunktshöhe` (m) |
| [`de_berlin`](providers/de_berlin.md) | `Messstellenname` | `Gewässer` | — | `Pegelnullpunkt (m +NHN)` (m) | `Ausprägung`, `Betreiber`, `Flusskilometer`, `Messstellenstatus` |
| [`de_bw`](providers/de_bw.md) | `Station` | `Gewässer` | — | — | — |
| [`de_niwis`](providers/de_niwis.md) | `name` | `gewaesser` | `ezgGroesse` (km²) | `hoehePnp` (m) | `bemerkung`, `betreiber`, `gkz`, `institution`, `lageGewaesser`, `landcode`, `lizenz` |
| [`de_nrw`](providers/de_nrw.md) | `station_name` | — | `EZG` (km2) | `Nullpunkt` (m) | `Betreiber`, `Datenpfleger`, `Errichtung`, `GewS`, `Kommune`, `Kreis`, `Meldepegel`, `Name`, `Zweck` |
| [`de_pegelonline`](providers/de_pegelonline.md) | `longname` | `water_longname` | — | `w_gauge_zero_value` (m) | `agency`, `number`, `shortname`, `water_shortname`; `km` (km) |
| [`de_rlp`](providers/de_rlp.md) | `messstelle` | `gewaesser` | — | `pnp_value_m` (m) | `pnp` |
| [`de_sh`](providers/de_sh.md) | `station_name` | `water_body_name` | `einzugsgebiet` (km²) | — | `betriebsstatus`, `contact_name`, `gewaesserfolge`, `pnp`, `pnp_gueltig_ab`, `stillgelegtAm` |
| [`dk_vanda`](providers/dk_vanda.md) | `name` | — | `catchmentAreaKm2` (km2) | — | `oldStationNumber`, `operatorCvr`, `operatorName`, `operatorStationId`, `stationOwnerCvr`, `stationOwnerName`, `stationUid` |
| [`ee_est`](providers/ee_est.md) | `nimi` | `veekogu_nimi` | `area` (km2) | — | `alg_kpv`, `ehak_tekst`, `kood`, `lopp_kpv`, `seisund`, `veekogu_kkr_kood`, `veekogu_tyyp_selg`, `veekogum_nimi`; `suudmest` (km) |
| [`es_aca`](providers/es_aca.md) | `DESC_ESTACION` | — | — | — | `DESC_CUENCA`, `DESC_SUBCUENCA`, `DESC_TERMINO_MUNICIPAL`, `DESC_TIPO_ESTACION`, `Superfície de conca drenada` |
| [`es_cedex`](providers/es_cedex.md) | `lugar` | `corriente` | `suprest` (km²) | `alti` (m) | `altimax` (m); `cod_saih`, `comentario`, `gr_cuenca`, `munombre`, `observ1`, `prov_nombre`, `serv`; `suprcnc` (km²) |
| [`fi_syke`](providers/fi_syke.md) | `Nimi` | — | — | — | `JarviNimi`, `JarviNro`, `KuntaNimi`, `Nro`, `PaaVesalNimi`, `Tila_Id`, `VesalNimi` |
| [`fr_hubeau`](providers/fr_hubeau.md) | `libelle_station` | `libelle_cours_eau`, `libelle_masse_eau` | `surface_bv` (km²) | `altitude_ref_alti_station` (m) | `altitude`, `altitude_site`, `code_bassin`, `code_commune`, `code_commune_station`, `code_cours_eau`, `code_departement`, `code_eu_bassin`, `code_eu_masse_eau`, `code_finalite_station`, `code_masse_eau`, `code_regime_station`, `code_region`, `code_sandre_reseau_station`, `code_site`, `code_sous_bassin`, `code_systeme_alti_site`, `code_troncon_hydro`, `date_fermeture_station`, `date_mise_en_service`, `date_mise_hors_service`, `date_ouverture_station`, `en_service`, `influence_locale_station`, `libelle_bassin`, `libelle_commune`, `libelle_departement`, `libelle_region`, `libelle_site`, `libelle_sous_bassin`, `nature_station`, `qualification_donnees_station`, `superficie_reelle`, `superficie_topo`, `type_entite_hydro`, `type_station` |
| [`fr_hydroportail`](providers/fr_hydroportail.md) | `label` | — | — | — | `entityStatus`, `site_bookmarkCode`, `site_label` |
| [`ie_opw`](providers/ie_opw.md) | `station_name` | `WTO_OBJECT` | `CATCHMENT_SIZE` (km²) | — | `FFWS`, `RBD`, `Stn_Class`, `catchment_name`, `station_gauge_datum`, `station_gauge_datum_unit`, `station_status` |
| [`il_iwa`](providers/il_iwa.md) | `שם עברית` | — | `שטח היקוות (קמ''ר)` (km2) | — | `מספר קבוצה`, `סטטוס תחנה נוכחי`, `שטח משותף`, `שם אנגלית`, `תאריך הקמה`, `תחום התנקזות של נחל ראשי` |
| [`is_imo`](providers/is_imo.md) | `station_name` | `river` | — | — | `active`, `owner`, `site_name`, `site_no`, `station_created`, `station_elevation`, `station_type` |
| [`it_arpae`](providers/it_arpae.md) | `name` | `subbasin_name` | — | `height` (m) | `basin_name`, `macroarea_name`, `maintainer`, `municipality_name`, `owner`, `province_name`, `region_name`; `river_gauge_datum` (m) |
| [`it_bolzano`](providers/it_bolzano.md) | `NAME_I`, `NAME_IT` | — | — | `ALT`, `ELEVATION` (m) | `NAME_D`, `NAME_DE`, `NAME_E`, `NAME_EN`, `NAME_L`, `NAME_LD` |
| [`it_lombardia`](providers/it_lombardia.md) | `nomestazione` | — | — | — | `provincia`, `quota` |
| [`it_piemonte`](providers/it_piemonte.md) | `denominazione`, `name`, `stazione` | `corso_acqua`, `river` | `basin_surface`, `superficie_bacino` (km2) | `quota_stazione`, `quote` (m) | `area`, `bacino_idrografico`, `basin`, `codice_istat_comune`, `codice_stazione`, `comune`, `data_fine_dati`, `data_inizio_dati`, `date_start_publication`, `indirizzo_localita`, `locality`, `municipality`, `note`, `periodo`, `province`, `province_sign`, `region`, `sigla_prov`, `station_type`, `tipo_staz`; `zero_hydrometric`, `zero_idrometrico` (m) |
| [`it_sir`](providers/it_sir.md) | `name` | `fiume` | `sup_kmq` (km2) | `quota` (m) | `comune`, `provincia`, `zona`; `zero_idrometrico` (m) |
| [`it_umbria`](providers/it_umbria.md) | `NOME_STAZIONE` | — | — | — | `COMUNE`, `LOCALITA`, `PROVINCIA` |
| [`lt_lhmt`](providers/lt_lhmt.md) | `name` | `waterBody` | — | — | — |
| [`lv_lvgmc`](providers/lv_lvgmc.md) | `NAME` | — | — | — | `BEGIN_DATE` |
| [`nl_rws`](providers/nl_rws.md) | `Naam` | — | — | — | `Omschrijving` |
| [`no_nve`](providers/no_nve.md) | `stationName` | `lakeName`, `reservoirName`, `riverName` | `drainageBasinArea` (km2) | `masl` (m) | `areaReservoirs`, `drainageBasinAreaNorway`, `lakeArea`, `regulationArea`, `remainingArea`, `reservoirAreaIn`, `reservoirAreaOut`, `transferAreaIn`, `transferAreaOut` (km2); `catchmentRegTypeName`, `councilName`, `councilNumber`, `countyName`, `firstYearRegulation`, `hierarchy`, `lakeNo`, `numberReservoirs`, `owner`, `regineNo`, `reservoirNo`, `stationStatusName`, `stationTypeName`; `reservoirVolumeIn`, `reservoirVolumeOut`, `volumeReservoirs` (million m3) |
| `pa_acp` | `Location` | `Río o Lago o Mar` | `Área de drenaje` (km²) | — | — |
| [`pe_senamhi`](providers/pe_senamhi.md) | `name` | `waterBody` | — | `altitude` (m) | `automaticCode`, `categoryAbbreviation`, `categoryDescription`, `categoryId`, `classId`, `conditionId`, `conventionalCode`, `departmentId`, `districtId`, `legacyStationId`, `levelType`, `provinceId`, `receptionTypeDescription`, `receptionTypeId`, `subTypeDescription`, `subTypeId`, `typeDescription`, `typeId`, `waterBodyType`, `zonalDirectionId` |
| [`pl_imgw`](providers/pl_imgw.md) | — | — | `area` (square kilometre) | `gauge_altitude` (m) | — |
| [`se_smhi`](providers/se_smhi.md) | `name` | — | `catchmentSize` (km2) | — | `active`, `catchmentName`, `catchmentNumber`, `measuringStations`, `owner` |
| [`si_arso`](providers/si_arso.md) | `Postaja`, `VODOMERNA POSTAJA`, `dropdown_postaja` | `VODOTOK`, `Vodotok`, `dropdown_vodotok` | `F (km2)`, `ZALEDJE - F (km2)` (km2) | — | `AKTIVNOST`, `H_do`, `H_od`, `Q_do`, `Q_od`, `T_do`, `T_od`; `STACIONAŽA (km)`, `Stacionaža (km)` (km) |
| [`th_thaiwater`](providers/th_thaiwater.md) | — | — | — | — | — |
| [`uk_ea`](providers/uk_ea.md) | `label` | `riverName` | `catchmentArea` (km2) | — | `RLOIid`, `colocatedStation`, `dataQualityMessage`, `dateClosed`, `dateOpened`, `nrfaStationID`, `stationGuid`, `stationReference`, `status`, `statusReason`, `wiskiID` |
| [`uk_nrfa`](providers/uk_nrfa.md) | `name` | `river` | `catchment-area` (km²) | `station-level` (m) | `benchmark`, `closed`, `factors-affecting-runoff`, `feh-pooling`, `feh-qmed`, `hydrometric-area`, `live-data`, `location`, `measuring-authority-id`, `measuring-authority-station-id`, `nhmp`, `opened`, `station-type` |
| [`us_usgs`](providers/us_usgs.md) | `monitoring_location_name` | — | `drainage_area` (sq mi) | `altitude` (feet) | `altitude_accuracy` (feet); `altitude_method_code`, `altitude_method_name`, `basin_code`, `country_code`, `county_code`, `county_name`, `district_code`, `horizontal_position_method_code`, `horizontal_positional_accuracy_code`, `hydrologic_unit_code`, `id`, `original_horizontal_datum`, `site_type`, `site_type_code`, `state_code`, `state_name`, `time_zone_abbreviation`, `uses_daylight_savings`, `vertical_datum_name`; `contributing_drainage_area` (sq mi) |
| [`za_iucma`](providers/za_iucma.md) | `feature_name` | — | — | — | `sub_basin` |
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
<summary><code>ar_ina</code> (12 fields)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `nombre` | `station_name` | No | `String` | Station name. | [Agency docs](https://alerta.ina.gob.ar/a5/yaml/apidocs_v3_1.yml) |
| `rio` | `water_body_name` | No | `String` | Watercourse name for the station. | [Agency docs](https://alerta.ina.gob.ar/a5/yaml/apidocs_v3_1.yml) |
| `tabla` | - | Yes | `String` | Alphanumeric identifier of the source network table containing the station. | [Agency docs](https://alerta.ina.gob.ar/a5/yaml/apidocs_v3_1.yml) |
| `propietario` | - | Yes | `String` | Station owner or operating organization. | [Agency docs](https://alerta.ina.gob.ar/a5/yaml/apidocs_v3_1.yml) |
| `pais` | - | Yes | `String` | First-order jurisdiction (country) where the station is located. | [Agency docs](https://alerta.ina.gob.ar/a5/yaml/apidocs_v3_1.yml) |
| `provincia` | - | Yes | `String` | Not documented | - |
| `localidad` | - | Yes | `String` | Locality where the station is located. | [Agency docs](https://alerta.ina.gob.ar/a5/yaml/apidocs_v3_1.yml) |
| `id_externo` | - | Yes | `String` | External station identifier from the contributing network. | [Agency docs](https://alerta.ina.gob.ar/a5/yaml/apidocs_v3_1.yml) |
| `abreviatura` | - | Yes | `String` | Not documented | - |
| `tipo` | - | Yes | `String` | Station type code. | [Agency docs](https://alerta.ina.gob.ar/a5/yaml/apidocs_v3_1.yml) |
| `automatica` | - | Yes | `Boolean` | Whether the station is automated. | [Agency docs](https://alerta.ina.gob.ar/a5/yaml/apidocs_v3_1.yml) |
| `habilitar` | - | Yes | `Boolean` | Whether the station is enabled. | [Agency docs](https://alerta.ina.gob.ar/a5/yaml/apidocs_v3_1.yml) |

</details>

<details>
<summary><code>ar_snih</code> (22 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `snih_leer_estaciones.Descripcion` | `station_name` | No | `String` | - | `snih_leer_estaciones` | Station name published by SNIH. | [Agency docs](https://snih.hidricosargentina.gob.ar/Filtros.aspx) |
| `Rio` | `water_body_name` | No | `String` | - | `snih_leer_estaciones` | Watercourse name published by SNIH (literal 'NA' on stations 12627 and 282338 is preserved verbatim). | [Agency docs](https://snih.hidricosargentina.gob.ar/Filtros.aspx) |
| `Area` | `drainage_area_km2` | No | `Float64` | `km²` | `snih_leer_estaciones` | Contributing catchment area in square kilometres per SNIH Publicaciones Hidrometeorológicas station sheets; agency values -999 (274 stations), 0 (97 stations), and outlier 10200000 km² (station 12622) are preserved verbatim. | [Agency docs](https://snih.hidricosargentina.gob.ar/Publicaciones/Datos/Metodo/Met_Est_Hid.pdf) |
| `Cota` | `elevation_m` | No | `Float64` | `m` | `snih_leer_estaciones` | Station altitude in metres (ALTITUD msnm per SNIH station sheets; vertical datum unset because SistemaCota uses unlabelled numeric codes); agency values -999 (107 stations), -99 (station 13413), and 0 (39 stations) are preserved verbatim. | [Agency docs](https://snih.hidricosargentina.gob.ar/Publicaciones/Datos/Metodo/Met_Est_Hid.pdf) |
| `Red` | - | Yes | `Int64` | - | `snih_leer_estaciones` | SNIH contributing hydrological network code, paired with snih_leer_lista_redes.Descripcion. | [Agency docs](https://snih.hidricosargentina.gob.ar/Filtros.aspx) |
| `Provincia` | - | Yes | `Int64` | - | `snih_leer_estaciones` | SNIH Argentine province code (1 to 23), paired with snih_filtros_js_provincias.Nombre. | [Agency docs](https://snih.hidricosargentina.gob.ar/Script/Filtros.js) |
| `Sistema` | - | Yes | `Int64` | - | `snih_leer_estaciones` | SNIH hydrological system code, paired with snih_leer_lista_sistemas.Descripcion. | [Agency docs](https://snih.hidricosargentina.gob.ar/Filtros.aspx) |
| `Cuenca` | - | Yes | `Int64` | - | `snih_leer_estaciones` | SNIH hydrological basin code, paired with snih_leer_lista_cuencas.Nombre (-1 on 4 stations and 0 on 1 station are unset). | [Agency docs](https://snih.hidricosargentina.gob.ar/Filtros.aspx) |
| `Subcuenca` | - | Yes | `String` | - | `snih_leer_estaciones` | Sub-basin name published by SNIH (non-empty placeholders such as '--', '-', and 'S/D' preserved verbatim). | [Agency docs](https://snih.hidricosargentina.gob.ar/Filtros.aspx) |
| `AfluenteDe` | - | Yes | `String` | - | `snih_leer_estaciones` | Receiving watercourse or tributary-of name published by SNIH. | [Agency docs](https://snih.hidricosargentina.gob.ar/Filtros.aspx) |
| `Departamento` | - | Yes | `String` | - | `snih_leer_estaciones` | Argentine administrative department name published by SNIH. | [Agency docs](https://snih.hidricosargentina.gob.ar/Filtros.aspx) |
| `Poblado` | - | Yes | `String` | - | `snih_leer_estaciones` | Nearest town or settlement name published by SNIH. | [Agency docs](https://snih.hidricosargentina.gob.ar/Filtros.aspx) |
| `Lugar` | - | Yes | `String` | - | `snih_leer_estaciones` | Site or landmark location label published by SNIH and shown in map popups and QMM station sheets. | [Agency docs](https://snih.hidricosargentina.gob.ar/Script/Mapa.js) |
| `MesHidrologico` | - | Yes | `Int64` | - | `snih_leer_estaciones` | Starting calendar month (1 to 12) of the station's hydrological year (año hidrológico), used to stamp annual discharge extrema (codes 105 and 106). | [Agency docs](https://snih.hidricosargentina.gob.ar/Publicaciones/Datos/Metodo/Met_Est_Hid.pdf) |
| `Tipo` | - | Yes | `String` | - | `snih_leer_estaciones` | Station parameter-class letter codes as of the 2026-12-18 listing snapshot (informational only): H (Hidrométrico), M (Meteorológico), G (Geohidrométrico), A (Calidad de Agua), N (Nivométrico). | [Agency docs](https://snih.hidricosargentina.gob.ar/Script/MuestraDatos.js) |
| `Transmision` | - | Yes | `String` | - | `snih_leer_estaciones` | Data transmission mode code as of the 2026-12-18 listing snapshot (informational only): T (telemetric), M (manual), A (automatic); M and A are grouped as conventional in the SNIH portal. | [Agency docs](https://snih.hidricosargentina.gob.ar/Script/Filtros.js) |
| `Alta` | - | Yes | `Date` | - | `snih_leer_estaciones` | Station opening or registration calendar date parsed from SNIH /Date(<epoch_ms>)/ (2 stations carry 1901-01-01). | [Agency docs](https://snih.hidricosargentina.gob.ar/Filtros.aspx) |
| `Baja` | - | Yes | `Date` | - | `snih_leer_estaciones` | Station deactivation calendar date as of the 2026-12-18 listing snapshot (informational only); 2200-12-31 is SNIH's open/active sentinel (585 active, 193 inactive from 1943-09-30 to 2023-06-07). | [Agency docs](https://snih.hidricosargentina.gob.ar/Script/Mapa.js) |
| `snih_leer_lista_redes.Descripcion` | - | Yes | `String` | - | `snih_leer_lista_redes` | Official SNIH contributing network name from Filtros.aspx/leerListaRedes joined on Red == Codigo. | [Agency docs](https://snih.hidricosargentina.gob.ar/Filtros.aspx) |
| `snih_leer_lista_sistemas.Descripcion` | - | Yes | `String` | - | `snih_leer_lista_sistemas` | Official SNIH hydrological system name from Filtros.aspx/leerListaSistemas joined on Sistema == Codigo. | [Agency docs](https://snih.hidricosargentina.gob.ar/Filtros.aspx) |
| `snih_leer_lista_cuencas.Nombre` | - | Yes | `String` | - | `snih_leer_lista_cuencas` | Official SNIH hydrological basin name from Filtros.aspx/leerListaCuencas joined on Cuenca == Codigo (null on 5 Sistema=20 stations with unset Cuenca codes -1 or 0). | [Agency docs](https://snih.hidricosargentina.gob.ar/Filtros.aspx) |
| `snih_filtros_js_provincias.Nombre` | - | Yes | `String` | - | `snih_filtros_js_provincias` | Official Argentine province name from Script/Filtros.js listaProvincias joined on Provincia == Codigo. | [Agency docs](https://snih.hidricosargentina.gob.ar/Script/Filtros.js) |

</details>

<details>
<summary><code>at_ehyd</code> (11 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | Yes | `String` | - | `messstellen_owf` | Official station name in the eHYD surface-water (OWF) registry. | [Agency docs](https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1/collections?f=application%2Fjson) |
| `gewaesser` | `water_body_name` | Yes | `String` | - | `messstellen_owf` | Water body name in the eHYD surface-water (OWF) registry. | [Agency docs](https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1/collections?f=application%2Fjson) |
| `messstellenart` | - | Yes | `String` | - | `messstellen_owf` | eHYD station type classification in the surface-water registry. | [Agency docs](https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1/collections?f=application%2Fjson) |
| `dienststelle` | - | Yes | `String` | - | `messstellen_owf` | Responsible Austrian hydrographic service office operating the station. | [Agency docs](https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1/collections?f=application%2Fjson) |
| `errichtet` | - | Yes | `Int64` | - | `messstellen_owf` | Year the surface-water station was established. | [Agency docs](https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1/collections?f=application%2Fjson) |
| `aufgelassen` | - | Yes | `Int64` | - | `messstellen_owf` | Year the surface-water station was decommissioned, when applicable. | [Agency docs](https://gis.lfrz.gv.at/api/geodata/i000501/ogc/features/v1/collections?f=application%2Fjson) |
| `orogr.Einzugsgebiet [km²]` | `drainage_area_km2` | Yes | `String` | `km²` | `owf_stammdaten` | Orographic catchment area in square kilometres from the eHYD station Stammdaten file. | [Agency docs](https://ehyd.gv.at/assets/documents/eHYD_Allgemein.pdf) |
| `messstelle` | `station_name` | Yes | `String` | - | `pegel_aktuell` | Station name in the eHYD Pegel Aktuell live telemetry feed. | [Agency docs](https://ehyd.gv.at/assets/documents/Aktuelle_Daten.pdf) |
| `gewasser` | `water_body_name` | Yes | `String` | - | `pegel_aktuell` | Water body name in the eHYD Pegel Aktuell live telemetry feed. | [Agency docs](https://ehyd.gv.at/assets/documents/Aktuelle_Daten.pdf) |
| `hd` | - | Yes | `String` | - | `pegel_aktuell` | Provincial hydrographic service (Hydrographischer Dienst) reporting the live telemetry station. | [Agency docs](https://ehyd.gv.at/assets/documents/Aktuelle_Daten.pdf) |
| `source_scopes` | - | Yes | `List(String)` | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>au_bom</code> (8 fields)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `station_name` | `station_name` | No | `String` | Not documented | - |
| `station_longname` | - | Yes | `String` | Not documented | - |
| `station_georefsystem` | - | Yes | `String` | Not documented | - |
| `site_no` | - | Yes | `String` | Not documented | - |
| `DATA_OWNER` | - | Yes | `String` | Not documented | - |
| `DATA_OWNER_NAME` | - | Yes | `String` | Not documented | - |
| `WDTF_REGULATION` | - | Yes | `String` | Not documented | - |
| `REGULATION_NAME` | - | Yes | `String` | Not documented | - |

</details>

<details>
<summary><code>ba_fhmzbih</code> (5 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `metadata_station_name` | `station_name` | No | `String` | - | Not documented | - |
| `metadata_river_name` | `water_body_name` | No | `String` | - | Not documented | - |
| `metadata_CATCHMENT_SIZE` | `drainage_area_km2` | Yes | `String` | `km²` | Not documented | - |
| `metadata_catchment_name` | - | Yes | `String` | - | Not documented | - |
| `metadata_site_no` | - | Yes | `String` | - | Not documented | - |

</details>

<details>
<summary><code>be_hic</code> (19 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `station_name` | `station_name` | No | `String` | `kiwis_station_list` | Published HIC station display name (typically location and river/waterway). | [Agency docs](https://hicws.vlaanderen.be/Manual_for_the_use_of_webservices_HIC.pdf) |
| `river_name` | `water_body_name` | No | `String` | `kiwis_station_list` | Published KiWIS river or navigable waterway name (null where HIC leaves river_name blank or '---'). | [Agency docs](https://hicws.vlaanderen.be/Manual_for_the_use_of_webservices_HIC.pdf) |
| `Portal_Bekken` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |
| `Portal_Rivier` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |
| `Portal_StationType` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |
| `object_type` | - | Yes | `String` | `kiwis_station_list` | Semicolon-delimited KiWIS station object-type tags (for example Surface water, Tidal station, Sediment station). | [Agency docs](https://hicws.vlaanderen.be/Manual_for_the_use_of_webservices_HIC.pdf) |
| `dataowner` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |
| `dataprovider` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |
| `site_no` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |
| `site_name` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |
| `Stationsnummer_voor_migratie` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |
| `Stationsnaam_voor_migratie` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |
| `station_gauge_datum` | - | Yes | `String` | `kiwis_station_list` | HIC KiWIS staff-gauge datum reference in m TAW (0.0 on most stations; published water levels are directly referenced to 0 m TAW). | [Agency docs](https://hicws.vlaanderen.be/) |
| `station_gauge_datum_postfix` | - | Yes | `String` | `kiwis_station_list` | Vertical datum postfix ('TAW', Tweede Algemene Waterpassing) for station_gauge_datum and water level series. | [Agency docs](https://hicws.vlaanderen.be/) |
| `Normaalpeil_H` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |
| `TidalReferenceStation` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |
| `TidalTimeDifferenceHW` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |
| `TidalTimeDifferenceLW` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |
| `station_timezone` | - | Yes | `String` | `kiwis_station_list` | Not documented | - |

</details>

<details>
<summary><code>be_vmm</code> (17 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `station_name` | `station_name` | No | `String` | - | `kiwis_station_list` | Published VMM Waterinfo station name from KiWIS getStationList. | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `river_name` | `water_body_name` | No | `String` | - | `kiwis_station_list` | Published river or watercourse name from KiWIS getStationList. | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `CATCHMENT_SIZE` | `drainage_area_km2` | No | `Float64` | `km2` | `kiwis_station_list` | Upstream catchment drainage area parsed verbatim from KiWIS CATCHMENT_SIZE strings in km². Preserves VMM's published values without rescaling; many legacy HIS_* stations and three active stations (L07_28E, L02_459, L08_114) carry 100x hectare-magnitude values. | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `station_longname` | - | Yes | `String` | - | `kiwis_station_list` | Alternative or extended KiWIS station label when populated. | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `Portal_Bekken` | - | Yes | `String` | - | `kiwis_station_list` | Flemish hydrographic river basin (bekken) displayed on Waterinfo.be. | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `river_code` | - | Yes | `String` | - | `kiwis_station_list` | VMM watercourse identifier code. | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `WTO_OBJECT` | - | Yes | `String` | - | `kiwis_station_list` | Watercourse or hydrological object label in VMM station custom attributes. | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `site_no` | - | Yes | `String` | - | `kiwis_station_list` | VMM KiWIS monitoring network site code (e.g. AOW_LIMNIGRAFEN, AOW_SAMENWERKING, ARW_MPS, EXT_OVL, EXT_WALLONIE, EXT_NL). | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `site_name` | - | Yes | `String` | - | `kiwis_station_list` | Human-readable VMM KiWIS monitoring network site name. | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `object_type` | - | Yes | `String` | - | `kiwis_station_list` | Semicolon-delimited KiWIS station classification tags (e.g. Surface Water, VMM IoT station, Water Quality). | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `dataowner` | - | Yes | `String` | - | `kiwis_station_list` | Data-owning organization for the station (e.g. VMM, VMM-ARW, Flemish provinces, polders, SPW, BIM, Dutch water boards). | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `dataprovider` | - | Yes | `String` | - | `kiwis_station_list` | Publishing data provider reported in KiWIS custom attributes (VMM). | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `station_status` | - | Yes | `String` | - | `kiwis_station_list` | Station operational status (Active or Closed) as of the 2026-12-30 catalogue snapshot when populated. | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `STA_TOWN` | - | Yes | `String` | - | `kiwis_station_list` | Municipality or town name when populated in station custom attributes. | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `station_gauge_datum` | - | Yes | `String` | - | `kiwis_station_list` | Verbatim KiWIS gauge-zero datum value (2026-12-30 snapshot; historical datum shifts are handled internally by KiWIS Absolute Value). | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `station_gauge_datum_unit` | - | Yes | `String` | - | `kiwis_station_list` | Verbatim gauge-zero vertical datum label as of the 2026-12-30 snapshot (TAW for Tweede Algemene Waterpassing, or unset when absent/placeholder '---'). | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |
| `station_georefsystem` | - | Yes | `String` | - | `kiwis_station_list` | Native projected coordinate reference system reported alongside WGS84 coordinates (Belge Lambert 72). | [Agency docs](https://www.waterinfo.vlaanderen.be/default.aspx?path=Public/Over%20waterinfo/FAQ%20open%20data) |

</details>

<details>
<summary><code>be_wal</code> (25 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `station_name` | `station_name` | No | `String` | - | `kiwis_station_list` | Not documented | - |
| `river_name` | `water_body_name` | No | `String` | - | `kiwis_station_list` | Not documented | - |
| `CATCHMENT_SIZE` | `drainage_area_km2` | No | `Float64` | `km2` | `kiwis_station_list` | Not documented | - |
| `station_longname` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `TYPE_STATION` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `ADMINISTRATEUR` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `RESEAUX` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `site_no` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `site_name` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `object_type` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `station_status` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `PAYS` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `REGION` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `PROVINCE` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `COMMUNE_LOCALITE` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `ISIN_COMMUNE` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `DISTHYDRO` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `BV_DCE` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `BASSIN_GESTION_WEB` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `CATEGORIE_COURS_DEAU` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `river_code` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `STA_PUBINT` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `STATEL` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `STABILITE_JAUGE` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |
| `station_timezone` | - | Yes | `String` | - | `kiwis_station_list` | Not documented | - |

</details>

<details>
<summary><code>bg_nimh</code> (6 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `пункт` | `station_name` | No | `String` | `registar_xmc_nimh_2025` | Not documented | - |
| `река` | `water_body_name` | No | `String` | `registar_xmc_nimh_2025` | Not documented | - |
| `стар № ХМС` | - | Yes | `String` | `registar_xmc_nimh_2025` | Not documented | - |
| `водно тяло` | - | Yes | `String` | `registar_xmc_nimh_2025` | Not documented | - |
| `честота (воден стоеж)` | - | Yes | `String` | `registar_xmc_nimh_2025` | Not documented | - |
| `БАСЕЙН` | - | Yes | `String` | `reki_data_const_b` | Not documented | - |

</details>

<details>
<summary><code>br_ana</code> (34 fields)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `Estacao_Nome` | `station_name` | No | `String` | Station name. | [Agency docs](https://www.gov.br/ana/pt-br/assuntos/monitoramento-e-eventos-criticos/monitoramento-hidrologico/orientacoes-manuais/manuais/manual-hidrowebservice_publica.pdf) |
| `Rio_Nome` | `water_body_name` | No | `String` | Not documented | - |
| `Area_Drenagem` | - | Yes | `String` | Not documented | - |
| `Altitude` | - | Yes | `String` | Not documented | - |
| `Codigo_Adicional` | - | Yes | `String` | Not documented | - |
| `Rio_Codigo` | - | Yes | `String` | Not documented | - |
| `codigobacia` | - | Yes | `String` | Hydrographic basin code (1 to 9). | [Agency docs](https://www.gov.br/ana/pt-br/assuntos/monitoramento-e-eventos-criticos/monitoramento-hidrologico/orientacoes-manuais/manuais/manual-hidrowebservice_publica.pdf) |
| `Bacia_Nome` | - | Yes | `String` | Not documented | - |
| `Sub_Bacia_Codigo` | - | Yes | `String` | Not documented | - |
| `Sub_Bacia_Nome` | - | Yes | `String` | Not documented | - |
| `UF_Estacao` | - | Yes | `String` | Federative unit (state) abbreviation where the station is located. | [Agency docs](https://www.gov.br/ana/pt-br/assuntos/monitoramento-e-eventos-criticos/monitoramento-hidrologico/orientacoes-manuais/manuais/manual-hidrowebservice_publica.pdf) |
| `UF_Nome_Estacao` | - | Yes | `String` | Not documented | - |
| `Municipio_Codigo` | - | Yes | `String` | Hydrological municipality code. | [Agency docs](https://www.gov.br/ana/pt-br/assuntos/monitoramento-e-eventos-criticos/monitoramento-hidrologico/orientacoes-manuais/manuais/manual-hidrowebservice_publica.pdf) |
| `Municipio_Nome` | - | Yes | `String` | Municipality name. | [Agency docs](https://www.gov.br/ana/pt-br/assuntos/monitoramento-e-eventos-criticos/monitoramento-hidrologico/orientacoes-manuais/manuais/manual-hidrowebservice_publica.pdf) |
| `Responsavel_Codigo` | - | Yes | `String` | Not documented | - |
| `Responsavel_Sigla` | - | Yes | `String` | Agency responsible for the station. | [Agency docs](https://www.gov.br/ana/pt-br/assuntos/monitoramento-e-eventos-criticos/monitoramento-hidrologico/orientacoes-manuais/manuais/manual-hidrowebservice_publica.pdf) |
| `Operadora_Codigo` | - | Yes | `String` | Operating agency code. | [Agency docs](https://www.gov.br/ana/pt-br/assuntos/monitoramento-e-eventos-criticos/monitoramento-hidrologico/orientacoes-manuais/manuais/manual-hidrowebservice_publica.pdf) |
| `Operadora_Sigla` | - | Yes | `String` | Agency operating and maintaining the station. | [Agency docs](https://www.gov.br/ana/pt-br/assuntos/monitoramento-e-eventos-criticos/monitoramento-hidrologico/orientacoes-manuais/manuais/manual-hidrowebservice_publica.pdf) |
| `Operando` | - | Yes | `String` | Operational status indicator (1 = active). | [Agency docs](https://www.gov.br/ana/pt-br/assuntos/monitoramento-e-eventos-criticos/monitoramento-hidrologico/orientacoes-manuais/manuais/manual-hidrowebservice_publica.pdf) |
| `Tipo_Estacao_Escala` | - | Yes | `String` | Not documented | - |
| `Tipo_Estacao_Registrador_Nivel` | - | Yes | `String` | Not documented | - |
| `Tipo_Estacao_Desc_Liquida` | - | Yes | `String` | Not documented | - |
| `Tipo_Estacao_Sedimentos` | - | Yes | `String` | Not documented | - |
| `Tipo_Estacao_Qual_Agua` | - | Yes | `String` | Not documented | - |
| `Tipo_Estacao_Telemetrica` | - | Yes | `String` | Not documented | - |
| `Tipo_Rede_Basica` | - | Yes | `String` | Not documented | - |
| `Tipo_Rede_Energetica` | - | Yes | `String` | Not documented | - |
| `Tipo_Rede_Estrategica` | - | Yes | `String` | Not documented | - |
| `Tipo_Rede_Navegacao` | - | Yes | `String` | Not documented | - |
| `Tipo_Rede_Sedimentos` | - | Yes | `String` | Not documented | - |
| `Tipo_Rede_Qual_Agua` | - | Yes | `String` | Not documented | - |
| `Tipo_Rede_Captacao` | - | Yes | `String` | Not documented | - |
| `Tipo_Rede_Classe_Vazao` | - | Yes | `String` | Not documented | - |
| `Tipo_Rede_Curso_Dagua` | - | Yes | `String` | Not documented | - |

</details>

<details>
<summary><code>ca_eccc</code> (11 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `STATION_NAME` | `station_name` | No | `String` | - | Official station name used for hydrometric station identification. | [Agency docs](https://collaboration.cmc.ec.gc.ca/cmc/hydrometrics/www/HYDAT_Definition_EN.pdf) |
| `DRAINAGE_AREA_GROSS` | `drainage_area_km2` | No | `Float64` | `km2` | Total surface area draining to the gauge site in square kilometres. | [Agency docs](https://collaboration.cmc.ec.gc.ca/cmc/hydrometrics/www/HYDAT_Definition_EN.pdf) |
| `DRAINAGE_AREA_EFFECT` | - | Yes | `Float64` | `km2` | Effective drainage area contributing runoff to the gauge site in square kilometres. | [Agency docs](https://collaboration.cmc.ec.gc.ca/cmc/hydrometrics/www/HYDAT_Definition_EN.pdf) |
| `PROV_TERR_STATE_LOC` | - | Yes | `String` | - | Two-character province, territory, or state code where the station is located. | [Agency docs](https://collaboration.cmc.ec.gc.ca/cmc/hydrometrics/www/HYDAT_Definition_EN.pdf) |
| `STATUS_EN` | - | Yes | `String` | - | English hydrometric data collection status (Active or Discontinued). | [Agency docs](https://collaboration.cmc.ec.gc.ca/cmc/hydrometrics/www/HYDAT_Definition_EN.pdf) |
| `STATUS_FR` | - | Yes | `String` | - | French hydrometric data collection status. | [Agency docs](https://collaboration.cmc.ec.gc.ca/cmc/hydrometrics/www/HYDAT_Definition_EN.pdf) |
| `CONTRIBUTOR_EN` | - | Yes | `String` | - | English name of the non-WSC agency contributing data to HYDAT. | [Agency docs](https://collaboration.cmc.ec.gc.ca/cmc/hydrometrics/www/HYDAT_Definition_EN.pdf) |
| `CONTRIBUTOR_FR` | - | Yes | `String` | - | French name of the non-WSC agency contributing data to HYDAT. | [Agency docs](https://collaboration.cmc.ec.gc.ca/cmc/hydrometrics/www/HYDAT_Definition_EN.pdf) |
| `VERTICAL_DATUM` | - | Yes | `String` | - | English descriptive name of the gauge vertical datum in HYDAT. | [Agency docs](https://collaboration.cmc.ec.gc.ca/cmc/hydrometrics/www/HYDAT_Definition_EN.pdf) |
| `REAL_TIME` | - | Yes | `Int64` | - | Indicator (1 or 0) of whether the station can deliver real-time or near-real-time data. | [Agency docs](https://collaboration.cmc.ec.gc.ca/cmc/hydrometrics/www/HYDAT_Definition_EN.pdf) |
| `RHBN` | - | Yes | `Int64` | - | Indicator (1 or 0) of Reference Hydrometric Basin Network membership. | [Agency docs](https://collaboration.cmc.ec.gc.ca/cmc/hydrometrics/www/HYDAT_Definition_EN.pdf) |

</details>

<details>
<summary><code>ch_foen</code> (16 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `data-name` | `station_name` | Yes | `String` | - | - | `station_directory` | Station name published in the FOEN hydrodaten.admin.ch station directory. | [Agency docs](https://www.hydrodaten.admin.ch/en/seen-und-fluesse/stations) |
| `data-hydro-body` | `water_body_name` | Yes | `String` | - | - | `station_directory` | Water body name published in the FOEN hydrodaten.admin.ch station directory. | [Agency docs](https://www.hydrodaten.admin.ch/en/seen-und-fluesse/stations) |
| `Catchment size` | `drainage_area_km2` | Yes | `String` | `km2` | - | `station_page` | Surface catchment area shown on the FOEN station information page (in km2). | [Agency docs](https://www.hydrodaten.admin.ch/en/seen-und-fluesse/stations) |
| `Station altitude` | `elevation_m` | Yes | `String` | `m` | `LN02` | `station_page` | Station altitude in metres above sea level (Swiss LN02) shown on the FOEN station page. | [Agency docs](https://www.hydrodaten.admin.ch/en/questions) |
| `Mean catchment altitude` | - | Yes | `String` | `m` | - | `station_page` | Mean elevation of the station catchment in metres above sea level shown on the FOEN station page. | [Agency docs](https://www.hydrodaten.admin.ch/en/seen-und-fluesse/stations) |
| `Glacial area` | - | Yes | `String` | `%` | - | `station_page` | Glacierized share of the station catchment in percent shown on the FOEN station page. | [Agency docs](https://www.hydrodaten.admin.ch/en/seen-und-fluesse/stations) |
| `name` | `station_name` | Yes | `String` | - | - | `station_api` | Station name returned by the FOEN Water Observations GraphQL API. | [Agency docs](https://data.bafu.admin.ch/dataproduct-water-observations) |
| `riverName` | `water_body_name` | Yes | `String` | - | - | `station_api` | Water body name returned by the FOEN Water Observations GraphQL API. | [Agency docs](https://data.bafu.admin.ch/dataproduct-water-observations) |
| `catchmentName` | - | Yes | `String` | - | - | `station_api` | Catchment name returned by the FOEN Water Observations GraphQL API. | [Agency docs](https://data.bafu.admin.ch/dataproduct-water-observations) |
| `status` | - | Yes | `String` | - | - | `station_api` | Operational status of the station (Aufgebaut for active, Aufgehoben for decommissioned). | [Agency docs](https://data.bafu.admin.ch/dataproduct-water-observations) |
| `adminName` | - | Yes | `String` | - | - | `station_api` | Name of the administrative unit for the station. | [Agency docs](https://data.bafu.admin.ch/dataproduct-water-observations) |
| `adminLevel` | - | Yes | `String` | - | - | `station_api` | Administrative level classification for adminName. | [Agency docs](https://data.bafu.admin.ch/dataproduct-water-observations) |
| `coverageFrom` | - | Yes | `String` | - | - | `station_api` | Earliest timestamp with available data reported by the FOEN API (ISO-8601 UTC). | [Agency docs](https://data.bafu.admin.ch/dataproduct-water-observations) |
| `coverageTo` | - | Yes | `String` | - | - | `station_api` | Latest timestamp with available data reported by the FOEN API (ISO-8601 UTC). | [Agency docs](https://data.bafu.admin.ch/dataproduct-water-observations) |
| `elevation` | `elevation_m` | Yes | `Float64` | `m` | - | `station_api` | Station elevation in metres above sea level returned by the FOEN Water Observations API (vertical datum unspecified). | [Agency docs](https://data.bafu.admin.ch/dataproduct-water-observations) |
| `source_scopes` | - | Yes | `List(String)` | - | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>cl_dga</code> (13 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `NOMBRE ESTACION` | `station_name` | No | `String` | - | `mapas2_historico` | Not documented | - |
| `ALTITUD` | `elevation_m` | Yes | `Int64` | `m` | `mapas2_historico` | Not documented | - |
| `COD_REGION` | - | Yes | `String` | - | `mapas2_historico` | Not documented | - |
| `REGION` | - | Yes | `String` | - | `mapas2_historico` | Not documented | - |
| `COMUNA` | - | Yes | `String` | - | `mapas2_historico` | Not documented | - |
| `Cuenca` | - | Yes | `String` | - | `informe_nacional` | Not documented | - |
| `SubCuenca` | - | Yes | `String` | - | `informe_nacional` | Not documented | - |
| `SubSubCuenca` | - | Yes | `String` | - | `informe_nacional` | Not documented | - |
| `Provincia` | - | Yes | `List(String)` | - | `informe_nacional` | Not documented | - |
| `Fecha Instalación` | - | Yes | `Date` | - | `informe_nacional` | Not documented | - |
| `Tipo de Estación` | - | Yes | `String` | - | `informe_nacional` | Not documented | - |
| `estado_estacion` | - | Yes | `String` | - | `mapas2_visor` | Not documented | - |
| `source_scopes` | - | Yes | `List(String)` | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>co_ideam</code> (17 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `Nombre` | `station_name` | No | `String` | `catalogo_estaciones` | Station name in the IDEAM national station catalogue. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Corriente` | `water_body_name` | No | `String` | `catalogo_estaciones` | Watercourse on which the station is located. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Altitud` | - | Yes | `String` | `catalogo_estaciones` | Reported height above sea level of the measurement station; unit and datum are not declared. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Categoria` | - | Yes | `String` | `catalogo_estaciones` | Station category according to its measurement class. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Tecnologia` | - | Yes | `String` | `catalogo_estaciones` | Measurement technology (conventional, automatic with telemetry, or automatic without telemetry). | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Estado` | - | Yes | `String` | `catalogo_estaciones` | Operational status of the measurement station. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Fecha_instalacion` | - | Yes | `String` | `catalogo_estaciones` | Installation timestamp or date string of the monitoring station. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Fecha_suspension` | - | Yes | `String` | `catalogo_estaciones` | Suspension timestamp or date string when the station was suspended. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Departamento` | - | Yes | `String` | `catalogo_estaciones` | Department where the station is located. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Municipio` | - | Yes | `String` | `catalogo_estaciones` | Municipality where the station is located. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Area_Operativa` | - | Yes | `String` | `catalogo_estaciones` | IDEAM operational area. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Area_Hidrografica` | - | Yes | `String` | `catalogo_estaciones` | Hydrographic area where the station is located. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Zona_Hidrografica` | - | Yes | `String` | `catalogo_estaciones` | Hydrographic zone where the station is located. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Subzona_Hidrografica` | - | Yes | `String` | `catalogo_estaciones` | Hydrographic subzone where the station is located. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Entidad` | - | Yes | `String` | `catalogo_estaciones` | Entity owning the station. | [Agency docs](https://www.datos.gov.co/Ambiente-y-Desarrollo-Sostenible/Cat-logo-Nacional-de-Estaciones-del-IDEAM/hp9r-jxuu) |
| `Red` | - | Yes | `String` | `catalogo_estaciones` | Not documented | - |
| `Subred` | - | Yes | `String` | `catalogo_estaciones` | Not documented | - |

</details>

<details>
<summary><code>cz_chmi</code> (5 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `PLO_STA` | `drainage_area_km2` | No | `Float64` | `km²` | Catchment area to the station in square kilometres (Czech: Plocha povodí ke stanici). | [Agency docs](https://opendata.chmi.cz/hydrology/read_me/Popis_kodu_historical.pdf) |
| `STATION_NAME` | `station_name` | No | `String` | - | Station name (Czech: Název objektu). | [Agency docs](https://opendata.chmi.cz/hydrology/read_me/Popis_kodu_historical.pdf) |
| `STREAM_NAME` | `water_body_name` | No | `String` | - | Watercourse name (Czech: Název toku). | [Agency docs](https://opendata.chmi.cz/hydrology/read_me/Popis_kodu_historical.pdf) |
| `DBC` | - | Yes | `String` | - | CHMI database object number (Czech: Databázové číslo objektu v databázi ČHMÚ). | [Agency docs](https://opendata.chmi.cz/hydrology/read_me/Popis_kodu_historical.pdf) |
| `HLGP4` | - | Yes | `String` | - | Fourth-order hydrological catchment code (Czech: Hydrologické povodí IV. řádu). | [Agency docs](https://opendata.chmi.cz/hydrology/read_me/Popis_kodu_historical.pdf) |

</details>

<details>
<summary><code>de_bayern</code> (13 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `n` | `station_name` | No | `String` | - | - | `gkd_map_pointer` | Station name from the GKD Bayern river map index (wasserstand, else abfluss, else wassertemperatur for temperature-only sites). | [Agency docs](https://www.gkd.bayern.de/de/fluesse) |
| `g` | `water_body_name` | No | `String` | - | - | `gkd_map_pointer` | Water body name from the GKD Bayern river map index (matches Stammdaten Gewässer across all stations). | [Agency docs](https://www.gkd.bayern.de/de/fluesse) |
| `Betreiber` | - | Yes | `String` | - | - | `gkd_stammdaten` | Responsible operating authority or agency for the gauging station (German: Betreiber). | [Agency docs](https://www.gkd.bayern.de/de/fluesse) |
| `Gemeinde` | - | Yes | `String` | - | - | `gkd_stammdaten` | Municipality where the gauging station is located (German: Gemeinde). | [Agency docs](https://www.gkd.bayern.de/de/fluesse) |
| `Landkreis` | - | Yes | `String` | - | - | `gkd_stammdaten` | Administrative district or independent city containing the station (German: Landkreis). | [Agency docs](https://www.gkd.bayern.de/de/fluesse) |
| `Einzugsgebiet` | `drainage_area_km2` | Yes | `String` | `km2` | - | `gkd_stammdaten_hydrometric` | Catchment area in square kilometres published in the hydrometric Stammdaten sheet (German decimal format with inline km2 unit; '--' when unpublished). | [Agency docs](https://www.gkd.bayern.de/de/fluesse/abfluss) |
| `gauge_zero_m` | `elevation_m` | No | `Float64` | `m` | from `gauge_zero_unit` | `gkd_stammdaten_hydrometric` | Gauge-zero altitude (Pegelnullpunktshöhe) in metres parsed from the hydrometric Stammdaten sheet above the station's published vertical datum, not ground elevation. | [Agency docs](https://www.gkd.bayern.de/de/fluesse/wasserstand) |
| `Pegelnullpunktshöhe` | - | Yes | `String` | `m` | - | `gkd_stammdaten_hydrometric` | Verbatim gauge-zero altitude string from the hydrometric Stammdaten sheet combining value, metre unit, and vertical datum (m NHN (DHHN2016), m NN (DHHN12), or m NN (Alt_System); '--' when unpublished). | [Agency docs](https://www.gkd.bayern.de/de/fluesse/wasserstand) |
| `Flusskilometer` | - | Yes | `String` | `km` | - | `gkd_stammdaten_hydrometric` | Verbatim river kilometre string along the watercourse from the hydrometric Stammdaten sheet (German decimal format with inline km unit; '--' when unpublished). | [Agency docs](https://www.gkd.bayern.de/de/fluesse/wasserstand) |
| `Geländehöhe` | - | Yes | `String` | `m` | - | `gkd_stammdaten_wassertemperatur` | Verbatim ground elevation string from the water-temperature-only Stammdaten sheet (metres above historic NN, m ü. NN); kept separate from core elevation_m because it is ground height rather than gauge-zero altitude. | [Agency docs](https://www.gkd.bayern.de/de/fluesse/wassertemperatur) |
| `Beobachtet seit` | - | Yes | `String` | - | - | `gkd_stammdaten_wassertemperatur` | Year observations began as published on the water-temperature-only Stammdaten sheet (German: Beobachtet seit; null when blank). | [Agency docs](https://www.gkd.bayern.de/de/fluesse/wassertemperatur) |
| `gauge_zero_unit` | `elevation_datum` | No | `String` | - | - | `gkd_stammdaten_hydrometric` | Not documented | - |
| `source_scopes` | - | Yes | `List(String)` | - | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>de_berlin</code> (8 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `Messstellenname` | `station_name` | No | `String` | - | - | `wasserportal_tabelle_ow` | Official station name from Wasserportal Berlin's surface-water station table (tabelle_ow). | [Agency docs](https://wasserportal.berlin.de/start.php?anzeige=tabelle_ow&messanzeige=ms_all) |
| `Gewässer` | `water_body_name` | No | `String` | - | - | `wasserportal_tabelle_ow` | Official German water-body name (Gewässer) from Wasserportal Berlin's station table. | [Agency docs](https://wasserportal.berlin.de/start.php?anzeige=tabelle_ow&messanzeige=ms_all) |
| `Pegelnullpunkt (m +NHN)` | `elevation_m` | No | `Float64` | `m` | from `pegelnullpunkt_datum` | `wasserportal_tabelle_ow` | Gauge-zero altitude (Pegelnullpunkt) in metres above Normalhöhennull (NHN) from each stage gauge's station info page (gauge zero, not ground elevation); null on the 12 owq water-temperature-only stations. | [Agency docs](https://wasserportal.berlin.de/) |
| `Betreiber` | - | Yes | `String` | - | - | `wasserportal_tabelle_ow` | Operating authority published in Wasserportal Berlin's station table (Land Berlin, WSV, or Land Mecklenburg-Vorpommern). | [Agency docs](https://wasserportal.berlin.de/start.php?anzeige=tabelle_ow&messanzeige=ms_all) |
| `Ausprägung` | - | Yes | `String` | - | - | `wasserportal_tabelle_ow` | Station hydrometric classification published in Wasserportal Berlin's station table (Wasserstand, Wasserstand \| Durchfluss, Online-Messstelle, or Messstation). | [Agency docs](https://wasserportal.berlin.de/start.php?anzeige=tabelle_ow&messanzeige=ms_all) |
| `Flusskilometer` | - | Yes | `Float64` | - | - | `wasserportal_tabelle_ow` | River stationing value (Flusskilometer) from Wasserportal Berlin's station table (blank and 'keine Angabe' mapped to null; no explicit unit suffix is printed in the header). | [Agency docs](https://wasserportal.berlin.de/start.php?anzeige=tabelle_ow&messanzeige=ms_all) |
| `Messstellenstatus` | - | Yes | `String` | - | - | `wasserportal_tabelle_ow` | Operational status published for Land Berlin stations (Aktiv, Inaktiv, Defekt, Inbetriebnahme); null on WSV and Land Mecklenburg-Vorpommern rows. | [Agency docs](https://wasserportal.berlin.de/start.php?anzeige=tabelle_ow&messanzeige=ms_all) |
| `pegelnullpunkt_datum` | `elevation_datum` | No | `String` | - | - | `wasserportal_tabelle_ow` | Not documented | - |

</details>

<details>
<summary><code>de_bw</code> (2 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `Station` | `station_name` | No | `String` | `udo_landespegel_kml` | Official LUBW Landespegel station name from UDO 4.0 KML export (preserves '(Add.)' suffixes verbatim; avoids double-space glitches on 2301 and 47540 in D Messstelle). | [Agency docs](https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel) |
| `Gewässer` | `water_body_name` | No | `String` | `udo_landespegel_kml` | Official water-body name (German: Gewässer) from UDO 4.0 KML export. | [Agency docs](https://umweltdaten.lubw.baden-wuerttemberg.de/w/landespegel) |

</details>

<details>
<summary><code>de_niwis</code> (12 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | No | `String` | - | - | `niwis_stammdaten` | Station name from NIWIS /api/daten/stammdaten. | [Agency docs](https://niwis-online.de/api/redaktion/215) |
| `gewaesser` | `water_body_name` | No | `String` | - | - | `niwis_stammdaten` | Water body name (German: Gewässer) from NIWIS /api/daten/stammdaten. | [Agency docs](https://niwis-online.de/api/redaktion/215) |
| `ezgGroesse` | `drainage_area_km2` | No | `Float64` | `km²` | - | `niwis_stammdaten` | Catchment area in square kilometres (German: EZG-Größe [km²]). | [Agency docs](https://niwis-online.de/api/redaktion/203) |
| `hoehePnp` | `elevation_m` | No | `Float64` | `m` | from `hoehensystem` | `niwis_stammdaten` | Gauge-zero altitude (Pegelnullpunkt) in metres above the station's verbatim hoehensystem vertical datum, not ground elevation. | [Agency docs](https://niwis-online.de/api/redaktion/203) |
| `landcode` | - | Yes | `String` | - | - | `niwis_stammdaten` | German jurisdiction code (Bundesland or federal WSV): DEXX for federal waterways plus 14 state codes (such as DEBY, DENW, and DETH). | [Agency docs](https://niwis-online.de/api/redaktion/seitenlink/DATENQUELLEN_UND_LIZENZEN) |
| `lizenz` | - | Yes | `String` | - | - | `niwis_stammdaten` | Per-station open licence string published by NIWIS (dl-zero-de/2.0, dl-by-de/2.0, dl-de/by-2-0, cc-by/4.0, or ShareAlike cc by-sa 3.0 on 10 gauges). | [Agency docs](https://niwis-online.de/api/redaktion/seitenlink/DATENQUELLEN_UND_LIZENZEN) |
| `institution` | - | Yes | `String` | - | - | `niwis_stammdaten` | Originating federal or state water authority name (German: Institution), used for source attribution. | [Agency docs](https://niwis-online.de/api/redaktion/seitenlink/DATENQUELLEN_UND_LIZENZEN) |
| `betreiber` | - | Yes | `String` | - | - | `niwis_stammdaten` | Operating agency or regional office responsible for the gauge (German: Betreiber). | [Agency docs](https://niwis-online.de/api/redaktion/203) |
| `gkz` | - | Yes | `Int64` | - | - | `niwis_stammdaten` | Not documented | - |
| `lageGewaesser` | - | Yes | `String` | - | - | `niwis_stammdaten` | Not documented | - |
| `bemerkung` | - | Yes | `String` | - | - | `niwis_stammdaten` | Agency remarks on gauge regulation, hydrometric conditions, or site changes (German: Bemerkungen); preserves '0' verbatim on 16 DENW (LANUV NRW) stations. | [Agency docs](https://niwis-online.de/api/redaktion/215) |
| `hoehensystem` | `elevation_datum` | No | `String` | - | - | `niwis_stammdaten` | Not documented | - |

</details>

<details>
<summary><code>de_nrw</code> (12 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `station_name` | `station_name` | No | `String` | - | `nrw_hydro` | Gauge name from LANUK's Hydrologische-Stationen-NRW CSV (232 gauges), OpenHygon-Pegel-Stationen_EPSG4326.txt fallback (12 post-2024-06-12 gauges), or hydro/ archive CSV filename (7 archive-only historical gauges). | [Agency docs](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/) |
| `EZG` | `drainage_area_km2` | No | `Float64` | `km2` | `nrw_hydro` | Catchment area (Einzugsgebiet) in km² from Hydrologische-Stationen-NRW CSV; published numeric values are preserved verbatim, including 0.0 on 3 gauges (2745400000100 Bliesheim2, 2764590000200 Hemer_Hüttenspring, 2850000000200 Veert) where 0.0 acts as an agency placeholder, while NA maps to null. | [Agency docs](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/) |
| `Nullpunkt` | `elevation_m` | No | `Float64` | `m` | `nrw_hydro` | Gauge-zero elevation (Pegelnullpunkt) in metres from Hydrologische-Stationen-NRW CSV; published numeric values are preserved verbatim, including 0.0 on 2 gauges (2764590000200 Hemer_Hüttenspring, 2721421000100 Langenfeld) and sentinel 9999.9 on 2766424000100 Rehringhausen. Per-station vertical datum (DHHN92 vs. DHHN2016) is unpublished. | [Agency docs](https://open.nrw/dataset/90dd4fb9-1182-455c-9154-ff465c1fe33d) |
| `Name` | - | Yes | `String` | - | `nrw_hydro` | NRW catchment polygon name (Einzugsgebiet) from Hydrologische-Stationen-NRW CSV. | [Agency docs](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/) |
| `Betreiber` | - | Yes | `String` | - | `nrw_hydro` | Station operator name as published in Hydrologische-Stationen-NRW CSV (older rows still show LANUV). | [Agency docs](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/) |
| `Datenpfleger` | - | Yes | `String` | - | `nrw_hydro` | Responsible regional data-stewardship office in Hydrologische-Stationen-NRW CSV. | [Agency docs](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/) |
| `Zweck` | - | Yes | `String` | - | `nrw_hydro` | Monitoring network tier (Grundmessnetz, Verdichtungsmessnetz, or Sondermessnetz des Landes). | [Agency docs](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/) |
| `Meldepegel` | - | Yes | `String` | - | `nrw_hydro` | Flood-reporting gauge indicator ('ja' or 'nein') in Hydrologische-Stationen-NRW CSV. | [Agency docs](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/) |
| `Errichtung` | - | Yes | `Date` | - | `nrw_hydro` | Station establishment date parsed from YYYYMMDD in Hydrologische-Stationen-NRW CSV. | [Agency docs](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/) |
| `Kommune` | - | Yes | `String` | - | `nrw_hydro` | Municipality (Kommune) where the gauge is located in Hydrologische-Stationen-NRW CSV. | [Agency docs](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/) |
| `Kreis` | - | Yes | `String` | - | `nrw_hydro` | Administrative district (Kreis) in Hydrologische-Stationen-NRW CSV. | [Agency docs](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/) |
| `GewS` | - | Yes | `Float64` | - | `nrw_hydro` | Not documented | [Agency docs](https://www.opengeodata.nrw.de/produkte/umwelt_klima/wasser/oberflaechengewaesser/hydro/) |

</details>

<details>
<summary><code>de_pegelonline</code> (9 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `longname` | `station_name` | No | `String` | - | - | Full PEGELONLINE station name (up to 255 characters). | [Agency docs](https://www.pegelonline.wsv.de/webservice/dokuRestapi) |
| `shortname` | - | Yes | `String` | - | - | Short PEGELONLINE station name (up to 40 characters). | [Agency docs](https://www.pegelonline.wsv.de/webservice/dokuRestapi) |
| `water_longname` | `water_body_name` | No | `String` | - | - | Full name of the water body, flattened from water.longname. | [Agency docs](https://www.pegelonline.wsv.de/webservice/dokuRestapi) |
| `water_shortname` | - | Yes | `String` | - | - | Short name of the water body, flattened from water.shortname. | [Agency docs](https://www.pegelonline.wsv.de/webservice/dokuRestapi) |
| `number` | - | Yes | `String` | - | - | PEGELONLINE station number (German: Pegelnummer). | [Agency docs](https://www.pegelonline.wsv.de/webservice/dokuRestapi) |
| `km` | - | Yes | `Float64` | `km` | - | River kilometre along the waterway (German: Flusskilometer). | [Agency docs](https://www.pegelonline.wsv.de/webservice/dokuRestapi) |
| `agency` | - | Yes | `String` | - | - | Operating waterway office or data-providing agency (German: Wasserstraßen- und Schifffahrtsamt or partner agency). | [Agency docs](https://www.pegelonline.wsv.de/webservice/dokuRestapi) |
| `w_gauge_zero_value` | `elevation_m` | No | `Float64` | `m` | from `w_gauge_zero_unit` | Gauge-zero altitude (Pegelnullpunkt) of the W stage timeseries in metres above the published vertical datum, not ground elevation. | [Agency docs](https://www.pegelonline.wsv.de/webservice/dokuRestapi) |
| `w_gauge_zero_unit` | `elevation_datum` | No | `String` | - | - | Not documented | - |

</details>

<details>
<summary><code>de_rlp</code> (5 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `messstelle` | `station_name` | No | `String` | - | - | `rest_v01_messstellen` | Not documented | - |
| `gewaesser` | `water_body_name` | No | `String` | - | - | `rest_v01_messstellen` | Not documented | - |
| `pnp_value_m` | `elevation_m` | No | `Float64` | `m` | from `pnp_datum` | `rest_v01_messstellen` | Gauge-zero altitude (Pegelnullpunkt) in metres above the published vertical datum, parsed from pnp (gauge zero, not ground elevation). | - |
| `pnp` | - | Yes | `String` | - | - | `rest_v01_messstellen` | Verbatim LfU RLP gauge-zero (Pegelnullpunkt) string combining the altitude value in metres and its parenthetical vertical datum. | - |
| `pnp_datum` | `elevation_datum` | No | `String` | - | - | `rest_v01_messstellen` | Not documented | - |

</details>

<details>
<summary><code>de_sh</code> (10 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `station_name` | `station_name` | No | `String` | - | `ckan_lfu` | Not documented | - |
| `water_body_name` | `water_body_name` | No | `String` | - | `ckan_lfu` | Not documented | - |
| `betriebsstatus` | - | Yes | `String` | - | `ckan_lfu` | Not documented | - |
| `contact_name` | - | Yes | `String` | - | `ckan_lfu` | Not documented | - |
| `einzugsgebiet` | `drainage_area_km2` | No | `Float64` | `km²` | `llur_stammdaten` | Catchment area in square kilometres (German: Größe des Einzugsgebiets in km²). | [Agency docs](https://opendata.schleswig-holstein.de/dataset/a78f23ef-7180-4274-96a3-b32150359035/resource/40cfad89-b3cc-4d6c-9b6d-465c271366cb/download/pegel-stammdaten.json) |
| `gewaesserfolge` | - | Yes | `String` | - | `llur_stammdaten` | Hydrographic river-chain hierarchy (German: Gewässerfolge); not populated for all stations. | [Agency docs](https://opendata.schleswig-holstein.de/dataset/a78f23ef-7180-4274-96a3-b32150359035/resource/40cfad89-b3cc-4d6c-9b6d-465c271366cb/download/pegel-stammdaten.json) |
| `stillgelegtAm` | - | Yes | `Date` | - | `llur_stammdaten` | Decommissioning date in ISO 8601 (German: Datum der Stilllegung). | [Agency docs](https://opendata.schleswig-holstein.de/dataset/a78f23ef-7180-4274-96a3-b32150359035/resource/40cfad89-b3cc-4d6c-9b6d-465c271366cb/download/pegel-stammdaten.json) |
| `pnp` | - | Yes | `Float64` | - | `llur_stammdaten` | Gauge-zero height (German: Höhe des Pegelnullpunkt); kept verbatim as an extra column because pegel-stammdaten.json states neither unit nor vertical datum and includes 0.0 values. | [Agency docs](https://opendata.schleswig-holstein.de/dataset/a78f23ef-7180-4274-96a3-b32150359035/resource/40cfad89-b3cc-4d6c-9b6d-465c271366cb/download/pegel-stammdaten.json) |
| `pnp_gueltig_ab` | - | Yes | `Date` | - | `llur_stammdaten` | Validity start date of the recorded gauge-zero height in ISO 8601 (German: Gültigkeit des Pegelnullpunkts). | [Agency docs](https://opendata.schleswig-holstein.de/dataset/a78f23ef-7180-4274-96a3-b32150359035/resource/40cfad89-b3cc-4d6c-9b6d-465c271366cb/download/pegel-stammdaten.json) |
| `source_scopes` | - | Yes | `List(String)` | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>dk_vanda</code> (9 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | No | `String` | - | `station_registry` | Station name in the VandA station registry. | [Agency docs](https://vandah.miljoeportal.dk/api/swagger/index.html) |
| `catchmentAreaKm2` | `drainage_area_km2` | No | `Float64` | `km2` | `station_registry` | Catchment area (oplandsareal) of the hydrometric station in square kilometres. | [Agency docs](https://vandah.miljoeportal.dk/api/swagger/index.html) |
| `stationOwnerName` | - | Yes | `String` | - | `station_registry` | Name of the organisation that owns the station. | [Agency docs](https://vandah.miljoeportal.dk/api/swagger/index.html) |
| `stationOwnerCvr` | - | Yes | `String` | - | `station_registry` | Danish CVR business register number of the station owner. | [Agency docs](https://vandah.miljoeportal.dk/api/swagger/index.html) |
| `operatorName` | - | Yes | `String` | - | `station_registry` | Name of the organisation operating the station. | [Agency docs](https://vandah.miljoeportal.dk/api/swagger/index.html) |
| `operatorCvr` | - | Yes | `String` | - | `station_registry` | Danish CVR business register number of the station operator. | [Agency docs](https://vandah.miljoeportal.dk/api/swagger/index.html) |
| `operatorStationId` | - | Yes | `String` | - | `station_registry` | Station identifier assigned by the field operator. | [Agency docs](https://vandah.miljoeportal.dk/api/swagger/index.html) |
| `oldStationNumber` | - | Yes | `String` | - | `station_registry` | Legacy station number recorded in VandA. | [Agency docs](https://vandah.miljoeportal.dk/api/swagger/index.html) |
| `stationUid` | - | Yes | `String` | - | `station_registry` | VandA station GUID identifier. | [Agency docs](https://vandah.miljoeportal.dk/api/swagger/index.html) |

</details>

<details>
<summary><code>ee_est</code> (12 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `nimi` | `station_name` | No | `String` | - | `f_seirejaamad_hj` | Monitoring station name in the Keskkonnaandmed f_seirejaamad registry. | [Agency docs](https://keskkonnaandmed.envir.ee/) |
| `veekogu_nimi` | `water_body_name` | No | `String` | - | `f_seirejaamad_hj` | Water-body name recorded in the Keskkonnaandmed f_seirejaamad registry. | [Agency docs](https://keskkonnaandmed.envir.ee/) |
| `kood` | - | Yes | `String` | - | `f_seirejaamad_hj` | Secondary or agency-specific station code (Muu kood) in f_seirejaamad. | [Agency docs](https://keskkonnaandmed.envir.ee/) |
| `veekogu_kkr_kood` | - | Yes | `String` | - | `f_seirejaamad_hj` | Estonian Environmental Register (KKR) code of the associated water body. | [Agency docs](https://keskkonnaandmed.envir.ee/) |
| `veekogu_tyyp_selg` | - | Yes | `String` | - | `f_seirejaamad_hj` | Water-body type description in Estonian (for example Jõgi, Oja, or Peakraav). | [Agency docs](https://keskkonnaandmed.envir.ee/) |
| `veekogum_nimi` | - | Yes | `String` | - | `f_seirejaamad_hj` | Water-body management unit (veekogum) name. | [Agency docs](https://keskkonnaandmed.envir.ee/) |
| `ehak_tekst` | - | Yes | `String` | - | `f_seirejaamad_hj` | Administrative location summary under Estonia's EHAK classification. | [Agency docs](https://keskkonnaandmed.envir.ee/) |
| `suudmest` | - | Yes | `Float64` | `km` | `f_seirejaamad_hj` | Distance from the river mouth in kilometres. | [Agency docs](https://keskkonnaandmed.envir.ee/) |
| `alg_kpv` | - | Yes | `Date` | - | `f_seirejaamad_hj` | Start date of station operation in f_seirejaamad. | [Agency docs](https://keskkonnaandmed.envir.ee/) |
| `lopp_kpv` | - | Yes | `Date` | - | `f_seirejaamad_hj` | End date of station operation in f_seirejaamad, when closed. | [Agency docs](https://keskkonnaandmed.envir.ee/) |
| `seisund` | - | Yes | `String` | - | `f_seirejaamad_hj` | Operational status of the monitoring station in Estonian. | [Agency docs](https://keskkonnaandmed.envir.ee/) |
| `area` | `drainage_area_km2` | No | `Float64` | `km2` | `estmodel_stations` | Not documented | - |

</details>

<details>
<summary><code>es_aca</code> (6 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `DESC_ESTACION` | `station_name` | No | `String` | `aca_wfs_control_auto` | Official ACA automatic control-network station name. | [Agency docs](https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=DescribeFeatureType&VERSION=2.0.0&TYPENAMES=AIGUA:AIGUA_XARXES_CONTROL_AUTO) |
| `DESC_CUENCA` | - | Yes | `String` | `aca_wfs_control_auto` | River basin name (conca) in ACA's automatic control network. | [Agency docs](https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=DescribeFeatureType&VERSION=2.0.0&TYPENAMES=AIGUA:AIGUA_XARXES_CONTROL_AUTO) |
| `DESC_SUBCUENCA` | - | Yes | `String` | `aca_wfs_control_auto` | River sub-basin name (subconca) in ACA's automatic control network. | [Agency docs](https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=DescribeFeatureType&VERSION=2.0.0&TYPENAMES=AIGUA:AIGUA_XARXES_CONTROL_AUTO) |
| `DESC_TERMINO_MUNICIPAL` | - | Yes | `String` | `aca_wfs_control_auto` | Municipality name (terme municipal) where the station is located. | [Agency docs](https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=DescribeFeatureType&VERSION=2.0.0&TYPENAMES=AIGUA:AIGUA_XARXES_CONTROL_AUTO) |
| `DESC_TIPO_ESTACION` | - | Yes | `String` | `aca_wfs_control_auto` | ACA automatic control-network station type (Aforament, Aforament -riu, or Qualitat Superficials). | [Agency docs](https://sig.gencat.cat/ows/AIGUA/wfs?SERVICE=WFS&REQUEST=DescribeFeatureType&VERSION=2.0.0&TYPENAMES=AIGUA:AIGUA_XARXES_CONTROL_AUTO) |
| `Superfície de conca drenada` | - | Yes | `Float64` | `aca_wfs_control_auto` | Not documented | - |

</details>

<details>
<summary><code>es_cedex</code> (13 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `lugar` | `station_name` | No | `String` | - | `cedex_estaf` | Gauging station location name in CEDEX estaf.csv (blank on station 5913). | [Agency docs](https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf) |
| `corriente` | `water_body_name` | No | `String` | - | `cedex_estaf` | Watercourse name joined from CEDEX basin lookup table cdr.csv via num_cuenca. | [Agency docs](https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf) |
| `suprest` | `drainage_area_km2` | No | `Float64` | `km²` | `cedex_estaf` | Catchment area draining to the gauging station (Superficie cuenca estación, km²). | [Agency docs](https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf) |
| `alti` | `elevation_m` | No | `Float64` | `m` | `cedex_estaf` | Station elevation in metres (Altitud estación; vertical datum not published). | [Agency docs](https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf) |
| `gr_cuenca` | - | Yes | `String` | - | `cedex_estaf` | Spanish hydrographic demarcation name joined from basin gr_cuenca.csv. | [Agency docs](https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf) |
| `munombre` | - | Yes | `String` | - | `cedex_estaf` | Municipality name joined from basin muni.csv via muni_id. | [Agency docs](https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf) |
| `prov_nombre` | - | Yes | `String` | - | `cedex_estaf` | Province name joined from basin prov.csv via muni.csv. | [Agency docs](https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf) |
| `serv` | - | Yes | `Int64` | - | `cedex_estaf` | Operational status flag in estaf.csv (1 = in service, 0 = historical/discontinued). | [Agency docs](https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf) |
| `cod_saih` | - | Yes | `String` | - | `cedex_estaf` | Co-located SAIH real-time telemetry station code when published in estaf.csv. | [Agency docs](https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf) |
| `suprcnc` | - | Yes | `Float64` | `km²` | `cedex_estaf` | Total watercourse catchment area (Superficie cuenca río, km²), distinct from station area suprest. | [Agency docs](https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf) |
| `altimax` | - | Yes | `Float64` | `m` | `cedex_estaf` | Maximum catchment elevation in metres (Altitud máxima cuenca; vertical datum not published). | [Agency docs](https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf) |
| `comentario` | - | Yes | `String` | - | `cedex_estaf` | Verbatim CEDEX station commentary (including 8 A 8 hydrological-day notices on 31 stations). | [Agency docs](https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf) |
| `observ1` | - | Yes | `String` | - | `cedex_estaf` | Verbatim CEDEX data-quality and revision alert (provisional years, modified records, rating-curve notes). | [Agency docs](https://ceh.cedex.es/anuarioaforos/anuario-2021-2022/CANTABRICO/Descripci%C3%B3n_Tablas_Mto.pdf) |

</details>

<details>
<summary><code>fi_syke</code> (8 fields)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `Nimi` | `station_name` | No | `String` | Not documented | - |
| `Nro` | - | Yes | `String` | Not documented | - |
| `KuntaNimi` | - | Yes | `String` | Not documented | - |
| `VesalNimi` | - | Yes | `String` | Not documented | - |
| `PaaVesalNimi` | - | Yes | `String` | Not documented | - |
| `JarviNimi` | - | Yes | `String` | Not documented | - |
| `JarviNro` | - | Yes | `String` | Not documented | - |
| `Tila_Id` | - | Yes | `Int64` | Operational status identifier from Syke's Tila lookup table (1=Jatkuva, 2=Lopetettu, 3=Satunnainen, 4=Ei poiminnassa, 5=Määräaikainen). | [Agency docs](https://rajapinnat.ymparisto.fi/api/Hydrologiarajapinta/1.1/odata/Tila) |

</details>

<details>
<summary><code>fr_hubeau</code> (52 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `hydrometrie/referentiel/stations.libelle_station` | `station_name` | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | Common name of the hydrometric station within its measuring site. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `hydrometrie/referentiel/stations.libelle_cours_eau` | `water_body_name` | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | Full name of the watercourse associated with the hydrometric station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `altitude_ref_alti_station` | `elevation_m` | No | `Float64` | `m` | from `hydrometrie/referentiel/stations.code_systeme_alti_site` | `hydrometrie/referentiel/stations` | Gauge-zero altitude in metres in the specified vertical reference system. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `code_site` | - | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | National code uniquely identifying the parent hydrometric site. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `libelle_site` | - | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | Reference title of the parent hydrometric site. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `hydrometrie/referentiel/stations.code_cours_eau` | - | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | SANDRE watercourse code associated with the hydrometric station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `type_station` | - | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | Hydrometric station category indicating the installed instrument type (such as LIMNI or DEB). | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `en_service` | - | Yes | `Boolean` | - | - | `hydrometrie/referentiel/stations` | Whether the hydrometric station is currently in service. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `date_ouverture_station` | - | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | Commissioning timestamp (UTC) when the hydrometric station began operating. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `date_fermeture_station` | - | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | Decommissioning timestamp (UTC) when the hydrometric station ceased operating. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `influence_locale_station` | - | Yes | `Int64` | - | - | `hydrometrie/referentiel/stations` | Code indicating local upstream or downstream hydraulic influence at the station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `code_regime_station` | - | Yes | `Int64` | - | - | `hydrometrie/referentiel/stations` | Flow-regime code (1 to 3) specifying the regime to which station data qualification applies. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `code_finalite_station` | - | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | SANDRE purpose code describing the hydrological role of the station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `qualification_donnees_station` | - | Yes | `Int64` | - | - | `hydrometrie/referentiel/stations` | Overall data quality qualification code for the hydrometric station by flow regime. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `code_sandre_reseau_station` | - | Yes | `List(String)` | - | - | `hydrometrie/referentiel/stations` | SANDRE codes of the monitoring networks collecting data from the station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `code_commune_station` | - | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | INSEE code of the commune where the hydrometric station is located. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `hydrometrie/referentiel/stations.libelle_commune` | - | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | Full name of the commune where the hydrometric station is located. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `hydrometrie/referentiel/stations.code_departement` | - | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | INSEE code of the department where the hydrometric station is located. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `hydrometrie/referentiel/stations.libelle_departement` | - | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | Full name of the department where the hydrometric station is located. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `hydrometrie/referentiel/stations.code_region` | - | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | INSEE code of the region where the hydrometric station is located. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `hydrometrie/referentiel/stations.libelle_region` | - | Yes | `String` | - | - | `hydrometrie/referentiel/stations` | Full name of the region where the hydrometric station is located. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `temperature/station.libelle_station` | `station_name` | Yes | `String` | - | - | `temperature/station` | SANDRE label of the river-temperature measuring station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `temperature/station.libelle_cours_eau` | `water_body_name` | Yes | `String` | - | - | `temperature/station` | SANDRE label of the hydrographic entity associated with the temperature station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `libelle_masse_eau` | `water_body_name` | Yes | `String` | - | - | `temperature/station` | Name of the water body associated with the temperature station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `altitude` | - | Yes | `Float64` | - | - | `temperature/station` | Altitude of the characteristic point of the temperature station (unit and datum unspecified in API). | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `superficie_topo` | - | Yes | `Float64` | - | - | `temperature/station` | Topographic catchment area of the temperature station (unit unspecified in API). | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `superficie_reelle` | - | Yes | `Float64` | - | - | `temperature/station` | Actual catchment area of the temperature station (unit unspecified in API). | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `temperature/station.code_cours_eau` | - | Yes | `String` | - | - | `temperature/station` | SANDRE code of the hydrographic entity associated with the temperature station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `code_troncon_hydro` | - | Yes | `String` | - | - | `temperature/station` | SANDRE code of the hydrographic reach associated with the temperature station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `code_masse_eau` | - | Yes | `String` | - | - | `temperature/station` | National water-body code associated with the temperature station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `code_eu_masse_eau` | - | Yes | `String` | - | - | `temperature/station` | European water-body code associated with the temperature station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `code_bassin` | - | Yes | `String` | - | - | `temperature/station` | National WFD (DCE) basin code for the temperature station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `libelle_bassin` | - | Yes | `String` | - | - | `temperature/station` | Name of the WFD (DCE) basin for the temperature station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `code_eu_bassin` | - | Yes | `String` | - | - | `temperature/station` | Not documented | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `code_sous_bassin` | - | Yes | `String` | - | - | `temperature/station` | European administrative WFD (DCE) sub-basin code for the temperature station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `libelle_sous_bassin` | - | Yes | `String` | - | - | `temperature/station` | Name of the administrative WFD (DCE) sub-basin for the temperature station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `nature_station` | - | Yes | `String` | - | - | `temperature/station` | SANDRE code for the nature of the temperature measuring station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `type_entite_hydro` | - | Yes | `String` | - | - | `temperature/station` | SANDRE code for the type of hydrographic entity associated with the temperature station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `date_mise_en_service` | - | Yes | `String` | - | - | `temperature/station` | Commissioning date of the temperature measuring station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `date_mise_hors_service` | - | Yes | `String` | - | - | `temperature/station` | Decommissioning date of the temperature measuring station. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `code_commune` | - | Yes | `String` | - | - | `temperature/station` | INSEE code of the commune to which the temperature station belongs. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `temperature/station.libelle_commune` | - | Yes | `String` | - | - | `temperature/station` | Name of the commune to which the temperature station belongs. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `temperature/station.code_departement` | - | Yes | `String` | - | - | `temperature/station` | INSEE code of the department to which the temperature station belongs. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `temperature/station.libelle_departement` | - | Yes | `String` | - | - | `temperature/station` | Name of the department to which the temperature station belongs. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `temperature/station.code_region` | - | Yes | `String` | - | - | `temperature/station` | INSEE code of the region to which the temperature station belongs. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `temperature/station.libelle_region` | - | Yes | `String` | - | - | `temperature/station` | INSEE name of the region to which the temperature station belongs. | [Agency docs](https://hubeau.eaufrance.fr/page/api-temperature-continu) |
| `altitude_site` | - | Yes | `Float64` | - | - | `hydrometrie/referentiel/sites` | Site altitude from the Hub'Eau hydrometric sites reference endpoint (unit unspecified in API). | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `hydrometrie/referentiel/sites.code_systeme_alti_site` | - | Yes | `Int64` | - | - | `hydrometrie/referentiel/sites` | SANDRE vertical reference system code for the hydrometric site altitude. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `surface_bv` | `drainage_area_km2` | No | `Float64` | `km²` | - | `hydrometrie/referentiel/sites` | Catchment drainage area of the hydrometric site in square kilometres. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `hydrometrie/referentiel/sites.libelle_cours_eau` | `water_body_name` | Yes | `String` | - | - | `hydrometrie/referentiel/sites` | Full name of the watercourse associated with the hydrometric site. | [Agency docs](https://hubeau.eaufrance.fr/page/api-hydrometrie) |
| `hydrometrie/referentiel/stations.code_systeme_alti_site` | `elevation_datum` | Yes | `Int64` | - | - | `hydrometrie/referentiel/stations` | Not documented | - |
| `source_scopes` | - | Yes | `List(String)` | - | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>fr_hydroportail</code> (4 fields)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `label` | `station_name` | No | `String` | Not documented | - |
| `entityStatus` | - | Yes | `String` | Not documented | - |
| `site_bookmarkCode` | - | Yes | `String` | Not documented | - |
| `site_label` | - | Yes | `String` | Not documented | - |

</details>

<details>
<summary><code>ie_opw</code> (10 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `station_name` | `station_name` | No | `String` | - | `hydro_stations` | Not documented | - |
| `WTO_OBJECT` | `water_body_name` | No | `String` | - | `hydro_stations` | Not documented | - |
| `CATCHMENT_SIZE` | `drainage_area_km2` | Yes | `String` | `km²` | `hydro_stations` | Not documented | - |
| `Stn_Class` | - | Yes | `String` | - | `hydro_stations` | Not documented | - |
| `station_status` | - | Yes | `String` | - | `hydro_stations` | Not documented | - |
| `RBD` | - | Yes | `String` | - | `hydro_stations` | Not documented | - |
| `catchment_name` | - | Yes | `String` | - | `hydro_stations` | Not documented | - |
| `FFWS` | - | Yes | `String` | - | `hydro_stations` | Not documented | - |
| `station_gauge_datum` | - | Yes | `Float64` | - | `hydro_stations` | Staff-gauge zero level referenced to Ordnance Datum (not ground elevation; datum name recorded in station_gauge_datum_unit). | [Agency docs](https://waterlevel.ie/hydro-data/html/wldatacollection.html) |
| `station_gauge_datum_unit` | - | Yes | `String` | - | `hydro_stations` | Ordnance Datum reference label for station_gauge_datum (such as Malin Head OSGM15 or Poolbeg). | [Agency docs](https://waterlevel.ie/hydro-data/html/wldatacollection.html) |

</details>

<details>
<summary><code>il_iwa</code> (8 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `שם עברית` | `station_name` | No | `String` | - | `hydro_station` | Not documented | - |
| `שטח היקוות (קמ''ר)` | `drainage_area_km2` | No | `Float64` | `km2` | `hydro_station` | Not documented | - |
| `תחום התנקזות של נחל ראשי` | - | Yes | `String` | - | `hydro_station` | Not documented | - |
| `שם אנגלית` | - | Yes | `String` | - | `hydro_station` | Not documented | - |
| `תאריך הקמה` | - | Yes | `String` | - | `hydro_station` | Not documented | - |
| `שטח משותף` | - | Yes | `String` | - | `hydro_station` | Indicator ('כן' = yes, 'לא' = no) flagging a drainage-basin area with at least 20% artificial disturbance (such as a reservoir or diversion), per hydro_station resource notes. | [Agency docs](https://data.gov.il/api/3/action/package_show?id=hydro_station) |
| `מספר קבוצה` | - | Yes | `String` | - | `hydro_station` | Not documented | - |
| `סטטוס תחנה נוכחי` | - | Yes | `String` | - | `hydro_station` | Current operational status of the station ('פעילה' = active, 'לא פעילה' = inactive). Informational only; reflects the 18 December 2026 snapshot (resource modified 1 December 2026) and may since have changed. | [Agency docs](https://data.gov.il/api/3/action/package_show?id=hydro_station) |

</details>

<details>
<summary><code>is_imo</code> (9 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `station_name` | `station_name` | No | `String` | `wiskiweb_surface_water_filters` | Station name published by IMO. | [Agency docs](https://vedurstofa.wiskiweb.kisters.cloud/config/config.json) |
| `river` | `water_body_name` | No | `String` | `wiskiweb_surface_water_filters` | Watercourse name published by IMO; preserves IMO's '---' placeholder verbatim on V486, V574, and V633. | [Agency docs](https://vedurstofa.wiskiweb.kisters.cloud/config/config.json) |
| `site_no` | - | Yes | `String` | `wiskiweb_surface_water_filters` | Not documented | - |
| `site_name` | - | Yes | `String` | `wiskiweb_surface_water_filters` | Not documented | - |
| `owner` | - | Yes | `String` | `wiskiweb_surface_water_filters` | Not documented | - |
| `station_type` | - | Yes | `String` | `wiskiweb_surface_water_filters` | Station type label published by IMO. | [Agency docs](https://vedurstofa.wiskiweb.kisters.cloud/config/config.json) |
| `active` | - | Yes | `String` | `wiskiweb_surface_water_filters` | Operational status label published by IMO ('Í Rekstri' for active stations, '0 mælir' for benchmark gauges). As listed on 19 December 2026; may since have changed. | [Agency docs](https://vedurstofa.wiskiweb.kisters.cloud/config/config.json) |
| `station_created` | - | Yes | `Date` | `wiskiweb_surface_water_filters` | Station creation or start date published by IMO. | [Agency docs](https://vedurstofa.wiskiweb.kisters.cloud/config/config.json) |
| `station_elevation` | - | Yes | `Float64` | `wiskiweb_surface_water_filters` | Station elevation above sea level as published by IMO without a stated unit or vertical datum; preserves 0.0 values verbatim (including inland gauges). | [Agency docs](https://vedurstofa.wiskiweb.kisters.cloud/config/config.json) |

</details>

<details>
<summary><code>it_arpae</code> (11 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | No | `String` | - | `arpae_station_registry` | Not documented | - |
| `subbasin_name` | `water_body_name` | No | `String` | - | `arpae_station_registry` | Not documented | - |
| `height` | `elevation_m` | No | `Float64` | `m` | `arpae_station_registry` | Not documented | - |
| `basin_name` | - | Yes | `String` | - | `arpae_station_registry` | Not documented | - |
| `macroarea_name` | - | Yes | `String` | - | `arpae_station_registry` | Not documented | - |
| `region_name` | - | Yes | `String` | - | `arpae_station_registry` | Not documented | - |
| `province_name` | - | Yes | `String` | - | `arpae_station_registry` | Not documented | - |
| `municipality_name` | - | Yes | `String` | - | `arpae_station_registry` | Not documented | - |
| `owner` | - | Yes | `String` | - | `arpae_station_registry` | Not documented | - |
| `maintainer` | - | Yes | `String` | - | `arpae_station_registry` | Not documented | - |
| `river_gauge_datum` | - | Yes | `Float64` | `m` | `arpae_station_registry` | Not documented | - |

</details>

<details>
<summary><code>it_bolzano</code> (11 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `NAME_I` | `station_name` | Yes | `String` | - | `v1_stations` | Italian station name in Open Meteo Data v1/stations (falls back to NAME_D when unavailable). | [Agency docs](https://data.civis.bz.it/de/dataset/1512fa49-3e97-40d7-9bdb-2fc76c9efe3c/resource/54aaa7f3-5bd2-4fe5-a242-75dd15c21c49/download/dokumentationopendatameteoitmm.pdf) |
| `NAME_D` | - | Yes | `String` | - | `v1_stations` | German station name in Open Meteo Data v1/stations. | [Agency docs](https://data.civis.bz.it/de/dataset/1512fa49-3e97-40d7-9bdb-2fc76c9efe3c/resource/54aaa7f3-5bd2-4fe5-a242-75dd15c21c49/download/dokumentationopendatameteoitmm.pdf) |
| `NAME_L` | - | Yes | `String` | - | `v1_stations` | Ladin station name in Open Meteo Data v1/stations (falls back to NAME_D when unavailable). | [Agency docs](https://data.civis.bz.it/de/dataset/1512fa49-3e97-40d7-9bdb-2fc76c9efe3c/resource/54aaa7f3-5bd2-4fe5-a242-75dd15c21c49/download/dokumentationopendatameteoitmm.pdf) |
| `NAME_E` | - | Yes | `String` | - | `v1_stations` | English station name in Open Meteo Data v1/stations (falls back to NAME_D when unavailable). | [Agency docs](https://data.civis.bz.it/de/dataset/1512fa49-3e97-40d7-9bdb-2fc76c9efe3c/resource/54aaa7f3-5bd2-4fe5-a242-75dd15c21c49/download/dokumentationopendatameteoitmm.pdf) |
| `ALT` | `elevation_m` | Yes | `Float64` | `m` | `v1_stations` | Station elevation in metres above sea level in Open Meteo Data v1/stations (no named vertical datum). | [Agency docs](https://data.civis.bz.it/de/dataset/1512fa49-3e97-40d7-9bdb-2fc76c9efe3c/resource/54aaa7f3-5bd2-4fe5-a242-75dd15c21c49/download/dokumentationopendatameteoitmm.pdf) |
| `NAME_IT` | `station_name` | Yes | `String` | - | `wfs_gauging_stations` | Not documented | - |
| `NAME_DE` | - | Yes | `String` | - | `wfs_gauging_stations` | Not documented | - |
| `NAME_LD` | - | Yes | `String` | - | `wfs_gauging_stations` | Not documented | - |
| `NAME_EN` | - | Yes | `String` | - | `wfs_gauging_stations` | Not documented | - |
| `ELEVATION` | `elevation_m` | Yes | `Float64` | `m` | `wfs_gauging_stations` | Retired station elevation in metres above sea level from the WFS GaugingStations layer (no named vertical datum). | [Agency docs](https://daten.buergernetz.bz.it/de/dataset/stazioni-idrometriche) |
| `source_scopes` | - | Yes | `List(String)` | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>it_lombardia</code> (3 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `nomestazione` | `station_name` | No | `String` | `nf78_nj6b` | Not documented | - |
| `provincia` | - | Yes | `String` | `nf78_nj6b` | Not documented | - |
| `quota` | - | Yes | `Float64` | `nf78_nj6b` | Not documented | - |

</details>

<details>
<summary><code>it_piemonte</code> (33 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `denominazione` | `station_name` | Yes | `String` | - | `meteoidro` | Not documented | - |
| `corso_acqua` | `water_body_name` | Yes | `String` | - | `meteoidro` | Not documented | - |
| `quota_stazione` | `elevation_m` | Yes | `Float64` | `m` | `meteoidro` | Not documented | - |
| `superficie_bacino` | `drainage_area_km2` | Yes | `Float64` | `km2` | `meteoidro` | Catchment area in square kilometres from the Arpa Piemonte MeteoIdro hydrological registry. | [Agency docs](https://www.arpa.piemonte.it/rischi_naturali/document/Guida_alla_lettura_dati_idrologici_-_Banca_Dati_Storica.pdf) |
| `codice_stazione` | - | Yes | `String` | - | `meteoidro` | Not documented | - |
| `zero_idrometrico` | - | Yes | `Float64` | `m` | `meteoidro` | Fixed local staff-gauge zero reference height in metres (Italian: zero idrometrico). | [Agency docs](https://www.arpa.piemonte.it/rischi_naturali/document/Guida_alla_lettura_dati_idrologici_-_Banca_Dati_Storica.pdf) |
| `bacino_idrografico` | - | Yes | `String` | - | `meteoidro` | Not documented | - |
| `meteoidro.comune` | - | Yes | `String` | - | `meteoidro` | Not documented | - |
| `codice_istat_comune` | - | Yes | `String` | - | `meteoidro` | Not documented | - |
| `sigla_prov` | - | Yes | `String` | - | `meteoidro` | Not documented | - |
| `indirizzo_localita` | - | Yes | `String` | - | `meteoidro` | Not documented | - |
| `tipo_staz` | - | Yes | `String` | - | `meteoidro` | Not documented | - |
| `data_inizio_dati` | - | Yes | `Date` | - | `meteoidro` | Not documented | - |
| `data_fine_dati` | - | Yes | `Date` | - | `meteoidro` | Not documented | - |
| `note` | - | Yes | `String` | - | `meteoidro` | Not documented | - |
| `name` | `station_name` | Yes | `String` | - | `rischi_naturali` | Not documented | - |
| `river` | `water_body_name` | Yes | `String` | - | `rischi_naturali` | Not documented | - |
| `quote` | `elevation_m` | Yes | `Float64` | `m` | `rischi_naturali` | Not documented | - |
| `basin_surface` | `drainage_area_km2` | Yes | `Float64` | `km2` | `rischi_naturali` | Not documented | - |
| `zero_hydrometric` | - | Yes | `Float64` | `m` | `rischi_naturali` | Not documented | - |
| `basin` | - | Yes | `String` | - | `rischi_naturali` | Not documented | - |
| `municipality` | - | Yes | `String` | - | `rischi_naturali` | Not documented | - |
| `province` | - | Yes | `String` | - | `rischi_naturali` | Not documented | - |
| `province_sign` | - | Yes | `String` | - | `rischi_naturali` | Not documented | - |
| `region` | - | Yes | `String` | - | `rischi_naturali` | Not documented | - |
| `area` | - | Yes | `String` | - | `rischi_naturali` | Not documented | - |
| `locality` | - | Yes | `String` | - | `rischi_naturali` | Not documented | - |
| `station_type` | - | Yes | `String` | - | `rischi_naturali` | Not documented | - |
| `date_start_publication` | - | Yes | `String` | - | `rischi_naturali` | Not documented | - |
| `stazione` | `station_name` | Yes | `String` | - | `flora` | Not documented | - |
| `flora.comune` | - | Yes | `String` | - | `flora` | Not documented | - |
| `periodo` | - | Yes | `String` | - | `flora` | Not documented | - |
| `source_scopes` | - | Yes | `List(String)` | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>it_sir</code> (8 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | No | `String` | - | `sir_toscana_registry` | Official SIR hydrometric station name from the historical archive inventory. | [Agency docs](https://www.sir.toscana.it/consistenza-rete) |
| `fiume` | `water_body_name` | No | `String` | - | `sir_toscana_registry` | Named river or stream (Fiume) at the gauge from SIR's historical archive inventory. | [Agency docs](https://www.sir.toscana.it/consistenza-rete) |
| `quota` | `elevation_m` | No | `Float64` | `m` | `sir_toscana_registry` | Station elevation in metres above sea level (Quota staz. slm [m]) from SIR's archive inventory; published values are preserved verbatim, including 0.0 on 61 stations (including inland stations where 0.0 is an agency missing-elevation sentinel) and negative coastal-plain elevations. No specific vertical datum is stated beyond 'slm'. | [Agency docs](https://www.sir.toscana.it/consistenza-rete) |
| `sup_kmq` | `drainage_area_km2` | No | `Float64` | `km2` | `sir_toscana_registry` | Sub-catchment drainage area in km² from SIR GeoServer WFS layer geo:cf_bacini_sottesi_2022 (strict verbatim station-ID join; upstream typo TO001004731 left unmapped). | [Agency docs](https://geo.sir.toscana.it/geoserver/geo/ows?service=WFS&version=1.0.0&request=DescribeFeatureType&typeName=geo:cf_bacini_sottesi_2022) |
| `zero_idrometrico` | - | Yes | `Float64` | `m` | `sir_toscana_registry` | Stage gauge zero elevation in metres above sea level (Zero idr. slm [m]) from SIR GeoServer WFS layer geo:cf_idrometri. | [Agency docs](https://geo.sir.toscana.it/geoserver/geo/ows?service=WFS&version=1.0.0&request=DescribeFeatureType&typeName=geo:cf_idrometri) |
| `comune` | - | Yes | `String` | - | `sir_toscana_registry` | Italian municipality (Comune) where the gauge is located. | [Agency docs](https://www.sir.toscana.it/consistenza-rete) |
| `provincia` | - | Yes | `String` | - | `sir_toscana_registry` | Two-letter Italian province code (Provincia). | [Agency docs](https://www.sir.toscana.it/consistenza-rete) |
| `zona` | - | Yes | `String` | - | `sir_toscana_registry` | Tuscany civil-protection alert zone code (Zone Allerta CFR, Del. 395/2015). | [Agency docs](https://dati.toscana.it/dataset/zone-allerta-395) |

</details>

<details>
<summary><code>it_umbria</code> (4 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `NOME_STAZIONE` | `station_name` | No | `String` | `umbria_ckan_storico` | Official Servizio Idrografico station name embedded in the daily storico observation archives (exact parity with sir_stazioni_meteo Elenco Stazioni across all matched stations). | [Agency docs](https://dati.regione.umbria.it/dataset/servizio-idrografico-dati-idrometro-livello-storico) |
| `COMUNE` | - | Yes | `String` | `umbria_ckan_storico` | Municipality (Comune) of the station from the daily storico observation archives (clean ASCII uppercase; avoids HTML-entity and UTF-8 mojibake present on 5 rows of Elenco Stazioni). | [Agency docs](https://dati.regione.umbria.it/dataset/servizio-idrografico-dati-idrometro-livello-storico) |
| `PROVINCIA` | - | Yes | `String` | `umbria_sir_stazioni_meteo` | Two-letter Italian province code (PG or TR) from sir_stazioni_meteo Elenco Stazioni; null for station 913200 (Terria di Contra), which is absent from the 2021-09-06 registry snapshot. | [Agency docs](https://dati.regione.umbria.it/dataset/sir_stazioni_meteo) |
| `LOCALITA` | - | Yes | `String` | `umbria_sir_stazioni_meteo` | Locality or site description (Località) from sir_stazioni_meteo Elenco Stazioni; blank strings normalized to null (null for 913300 Scheggino and 913200 Terria di Contra). | [Agency docs](https://dati.regione.umbria.it/dataset/sir_stazioni_meteo) |

</details>

<details>
<summary><code>lt_lhmt</code> (2 fields)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | No | `String` | Hydrological station name in the Meteo.lt API. | [Agency docs](https://api.meteo.lt/) |
| `waterBody` | `water_body_name` | No | `String` | Water-body name associated with the hydrological station in the Meteo.lt API. | [Agency docs](https://api.meteo.lt/) |

</details>

<details>
<summary><code>lv_lvgmc</code> (2 fields)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `NAME` | `station_name` | No | `String` | Hydrological station name. | [Agency docs](https://data.gov.lv/dati/lv/dataset/hidrometeorologiskie-noverojumi/resource/93fd5e2c-20c4-496e-a920-ff29bda20383) |
| `BEGIN_DATE` | - | Yes | `String` | Hydrological station operating start date as published verbatim (YYYY.MM.DD HH:MM:SS, no stated time zone; all retained stations carry 00:00:00 and this does not indicate coverage in the rolling 365-day observation archive). | [Agency docs](https://data.gov.lv/dati/lv/dataset/hidrometeorologiskie-noverojumi/resource/93fd5e2c-20c4-496e-a920-ff29bda20383) |

</details>

<details>
<summary><code>nl_rws</code> (2 fields)</summary>

| Column | Core mapping | In extra | Dtype | Summary | Source docs |
| --- | --- | --- | --- | --- | --- |
| `Naam` | `station_name` | No | `String` | Not documented | - |
| `Omschrijving` | - | Yes | `String` | Not documented | - |

</details>

<details>
<summary><code>no_nve</code> (31 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `drainageBasinArea` | `drainage_area_km2` | No | `Float64` | `km2` | Total drainage basin area in square kilometres. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `drainageBasinAreaNorway` | - | Yes | `Float64` | `km2` | Drainage basin area inside Norway in square kilometres. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `stationName` | `station_name` | No | `String` | - | Name of the gauging station. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `riverName` | `water_body_name` | Yes | `String` | - | Name of the river where the station is located. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `lakeName` | `water_body_name` | Yes | `String` | - | Name of the lake, if the station is located in a lake. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `reservoirName` | `water_body_name` | Yes | `String` | - | Name of the reservoir, if the station is located in a reservoir. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `transferAreaIn` | - | Yes | `Float64` | `km2` | Catchment area transferred into the drainage basin from other basins, in square kilometres. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `transferAreaOut` | - | Yes | `Float64` | `km2` | Catchment area regulated or transferred out to other drainage basins, in square kilometres. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `masl` | `elevation_m` | Yes | `Int64` | `m` | Station elevation in metres above sea level (vertical datum unspecified). | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `stationStatusName` | - | Yes | `String` | - | Operational status of the station in Norwegian (for example Aktiv or Nedlagt). | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `stationTypeName` | - | Yes | `String` | - | Station classification in Norwegian (for example Konsesjonspålagt stasjon or Forvaltningsstasjon). | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `owner` | - | Yes | `String` | - | Owner of the gauging station. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `councilNumber` | - | Yes | `String` | - | Norwegian municipality code (kommunenummer) where the station is located. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `councilName` | - | Yes | `String` | - | Norwegian municipality name (kommune) where the station is located. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `countyName` | - | Yes | `String` | - | Norwegian county name (fylke) where the station is located. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `regineNo` | - | Yes | `String` | - | Unique drainage-basin identifier from Norway's REGINE register. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `hierarchy` | - | Yes | `String` | - | Name of the river hierarchy where the station is located. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `lakeNo` | - | Yes | `Int64` | - | Lake number, if the station is located in a lake. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `lakeArea` | - | Yes | `Float64` | `km2` | Lake surface area in square kilometres, if the station is located in a lake. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `reservoirNo` | - | Yes | `String` | - | Unique reservoir number, if the station is located in a reservoir. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `regulationArea` | - | Yes | `Float64` | `km2` | Drainage area affected by regulation, in square kilometres. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `remainingArea` | - | Yes | `Float64` | `km2` | Remaining drainage area not affected by regulation (Uregulert restfelt), in square kilometres. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `catchmentRegTypeName` | - | Yes | `String` | - | Catchment regulation type in Norwegian (for example Uregulert or Regulert m/magasinregulering). | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `firstYearRegulation` | - | Yes | `Int64` | - | Year of first regulation in the drainage basin (0 when unregulated or unrecorded). | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `numberReservoirs` | - | Yes | `Int64` | - | Number of regulation reservoirs in the drainage basin. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `areaReservoirs` | - | Yes | `Float64` | `km2` | Total surface area of all regulation reservoirs in the drainage basin, in square kilometres. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `volumeReservoirs` | - | Yes | `Float64` | `million m3` | Total storage volume of all regulation reservoirs in the drainage basin, in million cubic metres. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `reservoirAreaIn` | - | Yes | `Float64` | `km2` | Surface area of reservoirs regulated or transferred into the drainage basin, in square kilometres. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `reservoirAreaOut` | - | Yes | `Float64` | `km2` | Surface area of reservoirs regulated or transferred out of the drainage basin, in square kilometres. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `reservoirVolumeIn` | - | Yes | `Float64` | `million m3` | Total volume of reservoirs regulated or transferred into the drainage basin, in million cubic metres. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |
| `reservoirVolumeOut` | - | Yes | `Float64` | `million m3` | Total volume of reservoirs regulated or transferred out of the drainage basin, in million cubic metres. | [Agency docs](https://hydapi.nve.no/swagger/v1/swagger.json) |

</details>

<details>
<summary><code>pa_acp</code> (4 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `Location` | `station_name` | No | `String` | - | `aquarius_webportal` | Station name as published in ACP's portal, including missing accents. | [Agency docs](https://panama.aquaticinformatics.net/) |
| `Río o Lago o Mar` | `water_body_name` | No | `String` | - | `anuario_2024` | River on which the gauge stands, from Table 16 of ACP's Anuario Hidrológico 2024. | [Agency docs](https://pancanal.com/wp-content/uploads/2021/09/Anuario-Hidrologico-2024.pdf) |
| `Área de drenaje` | `drainage_area_km2` | No | `Float64` | `km²` | `anuario_2024` | Drainage area in km² from Table 16 of ACP's Anuario Hidrológico 2024. | [Agency docs](https://pancanal.com/wp-content/uploads/2021/09/Anuario-Hidrologico-2024.pdf) |
| `source_scopes` | - | Yes | `List(String)` | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>pe_senamhi</code> (24 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | No | `String` | - | `station_registry` | Not documented | - |
| `altitude` | `elevation_m` | No | `Float64` | `m` | `station_registry` | Not documented | - |
| `legacyStationId` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `typeId` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `typeDescription` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `categoryId` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `categoryDescription` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `categoryAbbreviation` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `conditionId` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `subTypeId` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `subTypeDescription` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `classId` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `receptionTypeId` | - | Yes | `Int64` | - | `station_registry` | Not documented | - |
| `receptionTypeDescription` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `departmentId` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `provinceId` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `districtId` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `zonalDirectionId` | - | Yes | `String` | - | `station_registry` | Not documented | - |
| `waterBody` | `water_body_name` | No | `String` | - | `phisis_detail` | Not documented | - |
| `waterBodyType` | - | Yes | `String` | - | `phisis_detail` | Not documented | - |
| `levelType` | - | Yes | `String` | - | `phisis_detail` | Not documented | - |
| `automaticCode` | - | Yes | `String` | - | `phisis_detail` | Not documented | - |
| `conventionalCode` | - | Yes | `String` | - | `phisis_detail` | Not documented | - |
| `source_scopes` | - | Yes | `List(String)` | - | - | Source scopes containing this station record. | - |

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
<summary><code>se_smhi</code> (7 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | No | `String` | - | `smhi_hydroobs_parameters` | Station name published in SMHI HydroObs parameter listings. | [Agency docs](https://opendata.smhi.se/hydroobs/resources/station) |
| `catchmentSize` | `drainage_area_km2` | No | `Float64` | `km2` | `smhi_hydroobs_parameters` | Drainage area in km² from SMHI HydroObs parameter listings. Preserves SMHI's published numeric values verbatim, including 203 stations with -9999.0 (SMHI's missing-area sentinel) and 1 station (90050) with 0.0. | [Agency docs](https://www.smhi.se/data/hitta-data-for-en-plats/ladda-ner-observationer-fran-sjoar-och-vattendrag) |
| `catchmentName` | - | Yes | `String` | - | `smhi_hydroobs_parameters` | Main river basin name (huvudavrinningsområde), not necessarily the local river at the gauge; empty source strings are normalized to null. | [Agency docs](https://opendata.smhi.se/xsd/hydroobs_v1.xsd) |
| `catchmentNumber` | - | Yes | `Int64` | - | `smhi_hydroobs_parameters` | SMHI catchment identifier code (huvudavrinningsområdesnummer or coastal basin code). | [Agency docs](https://opendata.smhi.se/xsd/hydroobs_v1.xsd) |
| `owner` | - | Yes | `String` | - | `smhi_hydroobs_parameters` | Station operator or data owner (SMHI, Extern, Extern/SMHI, or '-' verbatim on 176 historical water-temperature stations with unspecified third-party owners). | [Agency docs](https://opendata.smhi.se/hydroobs/resources/station) |
| `measuringStations` | - | Yes | `String` | - | `smhi_hydroobs_parameters` | SMHI network classification: CORE (SMHIs stationsnät, maintained and quality-checked by SMHI) or ADDITIONAL (Övriga stationer, third-party agreement stations). | [Agency docs](https://opendata.smhi.se/hydroobs/resources/station) |
| `active` | - | Yes | `Boolean` | - | `smhi_hydroobs_parameters` | Whether SMHI marks the station as active ('live') in the HydroObs listing. As listed on 2026-12-21; may since have changed. | [Agency docs](https://opendata.smhi.se/hydroobs/resources/station) |

</details>

<details>
<summary><code>si_arso</code> (18 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `VODOMERNA POSTAJA` | `station_name` | Yes | `String` | - | `spisek_vodomernih_postaj` | Gauging station name in the ARSO Spisek vodomernih postaj workbook. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `VODOTOK` | `water_body_name` | Yes | `String` | - | `spisek_vodomernih_postaj` | Watercourse name in the ARSO Spisek vodomernih postaj workbook. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `ZALEDJE - F (km2)` | `drainage_area_km2` | Yes | `Float64` | `km2` | `spisek_vodomernih_postaj` | Catchment area in square kilometres from ARSO Spisek (88888.88 and 99999.99 indicate indeterminable area per LEGENDA). | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `STACIONAŽA (km)` | - | Yes | `Float64` | `km` | `spisek_vodomernih_postaj` | River chainage (distance along the watercourse) in kilometres from ARSO Spisek. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `AKTIVNOST` | - | Yes | `String` | - | `spisek_vodomernih_postaj` | Station operational status code in ARSO Spisek (D for active, N for inactive or decommissioned). | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `H_od` | - | Yes | `Int64` | - | `spisek_vodomernih_postaj` | First year with water-level (H) data in the ARSO database per Spisek LEGENDA. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `H_do` | - | Yes | `Int64` | - | `spisek_vodomernih_postaj` | Last year with water-level (H) data in the ARSO database per Spisek LEGENDA. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `Q_od` | - | Yes | `Int64` | - | `spisek_vodomernih_postaj` | First year with discharge (Q) data in the ARSO database per Spisek LEGENDA. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `Q_do` | - | Yes | `Int64` | - | `spisek_vodomernih_postaj` | Last year with discharge (Q) data in the ARSO database per Spisek LEGENDA. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `T_od` | - | Yes | `Int64` | - | `spisek_vodomernih_postaj` | First year with water-temperature (T) data in the ARSO database per Spisek LEGENDA. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `T_do` | - | Yes | `Int64` | - | `spisek_vodomernih_postaj` | Last year with water-temperature (T) data in the ARSO database per Spisek LEGENDA. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `Postaja` | `station_name` | Yes | `String` | - | `q_obdobne_stat` | Station name in the ARSO periodic discharge-statistics workbook. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `Vodotok` | `water_body_name` | Yes | `String` | - | `q_obdobne_stat` | Watercourse name in the ARSO periodic discharge-statistics workbook. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `F (km2)` | `drainage_area_km2` | Yes | `Float64` | `km2` | `q_obdobne_stat` | Catchment area in square kilometres from the ARSO periodic discharge-statistics workbook. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `Stacionaža (km)` | - | Yes | `Float64` | `km` | `q_obdobne_stat` | River chainage in kilometres from the ARSO periodic discharge-statistics workbook. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `dropdown_postaja` | `station_name` | Yes | `String` | - | `pov_arhiv_dropdown` | Station label from the ARSO hydrological archive dropdown selector. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `dropdown_vodotok` | `water_body_name` | Yes | `String` | - | `pov_arhiv_dropdown` | Watercourse label from the ARSO hydrological archive dropdown selector. | [Agency docs](https://vode.arso.gov.si/hidarhiv/) |
| `source_scopes` | - | Yes | `List(String)` | - | - | Source scopes containing this station record. | - |

</details>

<details>
<summary><code>th_thaiwater</code> (0 fields)</summary>

No provider-specific station metadata fields are declared in the packaged catalogue. Core geometry (`latitude`, `longitude`, `crs`) comes from the station catalogue; other shared core metadata columns are null.

</details>

<details>
<summary><code>uk_ea</code> (14 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `label` | `station_name` | Yes | `List(String)` | - | `hydrology_station_listing` | Published name or names of the station. | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |
| `riverName` | `water_body_name` | Yes | `List(String)` | - | `hydrology_station_listing` | Name or names of the river, or other water body, associated with the station. | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |
| `catchmentArea` | `drainage_area_km2` | No | `Float64` | `km2` | `hydrology_station_listing` | Area of the catchment related to this sampling point. | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |
| `dateOpened` | - | Yes | `Date` | - | `hydrology_station_listing` | Date on which the station opened. | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |
| `dateClosed` | - | Yes | `List(Date)` | - | `hydrology_station_listing` | Date or dates on which the station closed. | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |
| `stationGuid` | - | Yes | `List(String)` | - | `hydrology_station_listing` | Station unique identifier; may differ from station_id where the identifier was ambiguous. | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |
| `wiskiID` | - | Yes | `List(String)` | - | `hydrology_station_listing` | Identifier for the station in the WISKI hydrology dataset. | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |
| `stationReference` | - | Yes | `String` | - | `hydrology_station_listing` | Identifier for the telemetry feed used by the Environment Agency's National Flood Forecasting System. | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |
| `RLOIid` | - | Yes | `List(String)` | - | `hydrology_station_listing` | Identifier for the station, as used by River Levels On the Internet. | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |
| `nrfaStationID` | - | Yes | `String` | - | `hydrology_station_listing` | ID of the corresponding station in the National River Flow Archive (NRFA). | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |
| `colocatedStation` | - | Yes | `List(String)` | - | `hydrology_station_listing` | Identifiers of stations at the same location, in the same form as station_id. The agency publishes web links; RivRetrieve gives the identifier of each linked station, which may be outside this catalogue. | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |
| `status` | - | Yes | `List(String)` | - | `hydrology_station_listing` | Labels indicating whether the station is active, suspended or closed. As listed on 19 December 2026; may since have changed. | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |
| `statusReason` | - | Yes | `String` | - | `hydrology_station_listing` | Some explanation of the status, or change in status, of the station. As listed on 19 December 2026; may since have changed. | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |
| `dataQualityMessage` | - | Yes | `String` | - | `hydrology_station_listing` | Some explanation of the data quality statement of the station. As listed on 19 December 2026; may since have changed. | [Agency docs](https://environment.data.gov.uk/hydrology/doc/reference) |

</details>

<details>
<summary><code>uk_nrfa</code> (18 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `name` | `station_name` | No | `String` | - | - | Gauging station name in the UK National River Flow Archive. | [Agency docs](https://nrfaapps.ceh.ac.uk/nrfa/nrfa-api.html) |
| `river` | `water_body_name` | No | `String` | - | - | Name of the river monitored by the gauging station. | [Agency docs](https://nrfaapps.ceh.ac.uk/nrfa/nrfa-api.html) |
| `catchment-area` | `drainage_area_km2` | No | `Float64` | `km²` | - | Catchment area draining to the gauging station in square kilometres. | [Agency docs](https://nrfaapps.ceh.ac.uk/nrfa/nrfa-api.html) |
| `station-level` | `elevation_m` | No | `Float64` | `m` | from `station_altitude_datum` | Station altitude in metres, generally taken from the banks of the gauging station above Ordnance Datum (Great Britain) or Malin Head (Northern Ireland). | [Agency docs](https://nrfa.ceh.ac.uk/data/about-data/gauging-station-information/locational-information) |
| `location` | - | Yes | `String` | - | - | Name of the station location on the river. | [Agency docs](https://nrfaapps.ceh.ac.uk/nrfa/nrfa-api.html) |
| `measuring-authority-id` | - | Yes | `String` | - | - | Identifier of the measuring authority responsible for providing river flow data to the NRFA. | [Agency docs](https://nrfa.ceh.ac.uk/data/about-data/gauging-station-information/measuring-authorities) |
| `measuring-authority-station-id` | - | Yes | `String` | - | - | Station identifier assigned by the measuring authority. | [Agency docs](https://nrfa.ceh.ac.uk/data/about-data/gauging-station-information/measuring-authorities) |
| `hydrometric-area` | - | Yes | `Int64` | - | - | UK hydrometric area number containing the station. | [Agency docs](https://nrfa.ceh.ac.uk/data/about-data/gauging-station-information/hydrometric-areas) |
| `opened` | - | Yes | `String` | - | - | Not documented | - |
| `closed` | - | Yes | `String` | - | - | Not documented | - |
| `station-type` | - | Yes | `String` | - | - | Not documented | - |
| `factors-affecting-runoff` | - | Yes | `String` | - | - | Not documented | - |
| `benchmark` | - | Yes | `Boolean` | - | - | Whether the station belongs to the UK Benchmark Network of near-natural catchments. | [Agency docs](https://nrfa.ceh.ac.uk/data/uk-benchmark-network) |
| `nhmp` | - | Yes | `Boolean` | - | - | Whether the station is included in the National Hydrological Monitoring Programme (NHMP). | [Agency docs](https://nrfa.ceh.ac.uk/nhmp) |
| `feh-pooling` | - | Yes | `Boolean` | - | - | Not documented | - |
| `feh-qmed` | - | Yes | `Boolean` | - | - | Not documented | - |
| `live-data` | - | Yes | `Boolean` | - | - | Not documented | - |
| `station_altitude_datum` | `elevation_datum` | No | `String` | - | - | Not documented | - |

</details>

<details>
<summary><code>us_usgs</code> (25 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source unit | Datum | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `monitoring_location_name` | `station_name` | No | `String` | - | - | Official name of the monitoring location in the USGS database. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `drainage_area` | `drainage_area_km2` | Yes | `Float64` | `sq mi` | - | Total topographic drainage area above the monitoring location, in square miles. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `altitude` | `elevation_m` | Yes | `Float64` | `feet` | from `vertical_datum` | Altitude of the monitoring location in feet referenced to vertical_datum. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `id` | - | Yes | `String` | - | - | Unique monitoring location identifier combining agency code and location number (for example USGS-01646500). | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `site_type_code` | - | Yes | `String` | - | - | Code describing the hydrologic setting of the monitoring location. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `site_type` | - | Yes | `String` | - | - | Description of the hydrologic setting of the monitoring location. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `hydrologic_unit_code` | - | Yes | `String` | - | - | Hydrologic unit code (HUC) for the monitoring location. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `basin_code` | - | Yes | `String` | - | - | Two-digit USGS State Office drainage basin code subdividing the 8-digit HUC. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `contributing_drainage_area` | - | Yes | `Float64` | `sq mi` | - | Contributing drainage area in square miles when different from total drainage area. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `vertical_datum_name` | - | Yes | `String` | - | - | Full name of the vertical datum used for altitude at the monitoring location. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `altitude_accuracy` | - | Yes | `Float64` | `feet` | - | Accuracy of the monitoring location altitude, in feet. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `altitude_method_code` | - | Yes | `String` | - | - | Code representing the method used to measure altitude. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `altitude_method_name` | - | Yes | `String` | - | - | Name of the method used to measure altitude. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `horizontal_positional_accuracy_code` | - | Yes | `String` | - | - | Code indicating the horizontal accuracy of the latitude and longitude values. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `horizontal_position_method_code` | - | Yes | `String` | - | - | Code indicating the method used to determine latitude and longitude values. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `original_horizontal_datum` | - | Yes | `String` | - | - | Original horizontal datum used to determine coordinates prior to conversion to EPSG:4326. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `country_code` | - | Yes | `String` | - | - | Code for the country in which the monitoring location is situated. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `state_code` | - | Yes | `String` | - | - | Two-digit ANSI (formerly FIPS) code for the state or equivalent subdivision. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `state_name` | - | Yes | `String` | - | - | Name of the state or equivalent subdivision in which the monitoring location is situated. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `county_code` | - | Yes | `String` | - | - | ANSI code for the county or county equivalent in which the monitoring location is situated. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `county_name` | - | Yes | `String` | - | - | Name of the county or county equivalent in which the monitoring location is situated. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `district_code` | - | Yes | `String` | - | - | FIPS state code identifying the USGS Water Science Center managing the monitoring location. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `time_zone_abbreviation` | - | Yes | `String` | - | - | Short abbreviation describing the time zone used by the monitoring location. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `uses_daylight_savings` | - | Yes | `String` | - | - | Flag indicating whether the monitoring location observes daylight saving time. | [Agency docs](https://api.waterdata.usgs.gov/ogcapi/v1/collections/monitoring-locations/schema?f=json) |
| `vertical_datum` | `elevation_datum` | No | `String` | - | - | Not documented | - |

</details>

<details>
<summary><code>za_iucma</code> (2 fields)</summary>

| Column | Core mapping | In extra | Dtype | Source scope | Summary | Source docs |
| --- | --- | --- | --- | --- | --- | --- |
| `feature_name` | `station_name` | No | `String` | `waterdss_gis_flowgauges` | Official IUCMA Water DSS flow-gauge name from IUCMA/FlowGauges (typically '<River> at <Location>' or dam-outflow/canal description). | [Agency docs](https://riverops.iucma.co.za/dashboard/timeseriesview) |
| `sub_basin` | - | Yes | `String` | `waterdss_jstree` | Inkomati-Usuthu Water Management Area sub-basin group in IUCMA Water DSS (Crocodile, Inkomati, Sabie-Sand, or Usuthu). | [Agency docs](https://riverops.iucma.co.za/dashboard/timeseriesview) |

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
drainage-basin, transfer, and regulation area columns, and the source reports
null for the four shown below:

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

For USGS `altitude`, core `elevation_m` converts published feet values to metres
and pairs them with `elevation_datum` (from `vertical_datum`), while `extra=True`
retains the raw `Float64` value in feet in `altitude`:

```python
usgs = rr.find(provider="us_usgs", station="07374000")
elevation = rr.metadata(usgs, extra=True).row(0, named=True)

print(elevation["elevation_m"], elevation["elevation_datum"])
# 0.0 NAVD88

print(elevation["altitude"])
# 0.0
```

Converting `altitude` into `elevation_m` does not assess whether zero is
plausible or change the elevation's physical reference point, unit, or datum.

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

- [AVP Sava's terms](providers/ba_fhmzbih.md#terms-and-citation) describe
  displayed and downloaded data as informational only and leave a reuse licence
  unestablished. Packaged station metadata is restricted to non-PII factual
  station-and-basin discovery attributes and excluded from RivRetrieve's MIT
  licence.
- [DGA/MOP's terms](providers/cl_dga.md#terms-and-citation) authorize non-commercial
  reproduction with clear source attribution, require written permission for
  promotional materials or other media, and leave dataset-specific open
  licensing unestablished.
- [HydroPortail's terms](providers/fr_hydroportail.md#terms-and-citation) leave
  a reuse licence and standard citation unestablished. Packaged station metadata
  is restricted to non-PII factual station-and-site discovery attributes from
  the station inventory and excluded from RivRetrieve's MIT licence.
- [IDEAM's terms](providers/co_ideam.md#terms-and-citation) require source attribution
  to IDEAM and apply CC BY-SA 4.0. Adaptations must follow the licence's share-alike conditions.
- [LfU / GKD Bayern's terms](providers/de_bayern.md#terms-and-citation) apply CC BY 4.0 to
  downloadable hydrological data and require attribution
  (`Datenquelle: Bayerisches Landesamt für Umwelt, www.lfu.bayern.de`).
- [SenMVKU / Wasserportal Berlin's terms](providers/de_berlin.md#terms-and-citation) apply
  Datenlizenz Deutschland – Namensnennung – Version 2.0 (`dl-de/by-2-0`) and require
  attribution (`Wasserportal Berlin / [Titel des Datensatzes/ Nummer der Messstelle]`).
- [LfU RLP's terms](providers/de_rlp.md#terms-and-citation) apply CC BY 4.0 across
  Wasserportal RLP and require attribution to `Landesamt für Umwelt RLP`, a link to
  the licence and data, access/status dates, and an indication of any modifications.
- [LUBW's UIS terms](providers/de_bw.md#terms-and-citation) (`UIS-Nutzungsvereinbarung`)
  permit free reuse with mandatory attribution (`Grundlage: Daten aus dem
  Umweltinformationssystem (UIS) der LUBW Landesanstalt für Umwelt Baden-Württemberg`)
  and leave a short SPDX licence identifier unestablished (`license` is `None`).
- [LfU SH's terms](providers/de_sh.md#terms-and-citation) combine CC BY 4.0 (`LfU-SH`)
  for CKAN `Pegel` datasets and observation CSVs with Datenlizenz Deutschland
  Namensnennung 2.0 (`dl-by-de/2.0`, `LLUR-SH`) for the frozen 2020-01-22
  `pegel-stammdaten` supplement (465/514 stations), leaving scalar `license` and
  `citation` unset (`None`).
- [Keskkonnaagentuur's terms](providers/ee_est.md#terms-and-citation) apply CC BY 4.0 and
  require source attribution under Section 13(4) of Estonia's Environmental Monitoring Act
  (*Keskkonnaseire seadus* § 13(4)).
- [MITECO & CEDEX's terms](providers/es_cedex.md#terms-and-citation) authorize free
  reuse with attribution (`Fuente: «© Ministerio para la Transición Ecológica y el Reto
  Demográfico»`), carry informative/provisional data disclaimers, and leave an SPDX
  licence identifier unestablished (`license` is `None`).
- [NIMH's Open Data Terms](providers/bg_nimh.md#terms-and-citation) permit reuse
  under Directive (EU) 2019/1024, Directive 2003/4/EC, and INSPIRE Directive
  2007/2/EC with mandatory attribution to НИМХ / NIMH and a transformation
  notice, without stating a named open-licence identifier.
- [OPW's terms](providers/ie_opw.md#terms-and-citation) apply CC BY 4.0 and require
  attribution to the Office of Public Works (`source http://waterlevel.ie/hydro-data/ - provided by the Office of Public Works.`).
- [ARPAE-SIMC's terms](providers/it_arpae.md#terms-and-citation) apply CC BY 4.0 and require
  attribution to `Arpae Emilia-Romagna` (`https://www.arpae.it/`), a link to the licence,
  and indication if modifications were made.
- [Arpa Piemonte's terms](providers/it_piemonte.md#terms-and-citation) apply CC BY 4.0 and
  require attribution (`Fonte: Arpa Piemonte - www.arpa.piemonte.it`, and
  `Arpa Piemonte - Geoportale` for FLORA/RESBA).
- [Regione Umbria's terms](providers/it_umbria.md#terms-and-citation) apply CC-BY 4.0 and
  require citing the source and linking the original portal page where possible
  (`https://dati.regione.umbria.it/notelegali/`).
- [LHMT's terms](providers/lt_lhmt.md#terms-and-citation) require source attribution
  and apply CC BY-SA 4.0 unless stated otherwise. Adaptations must follow the licence's share-alike conditions.
- [Waterinfo HIC's terms](providers/be_hic.md#terms-and-citation) reserve all intellectual
  property rights, state data are intended for information and non-commercial purposes,
  and require attribution (`Flanders Hydraulics Research. Measurements and forecasts from
  the database of the Hydrological Information Centre [DATA]. [date of retrieval: dd/mm/jjjj].`).
- [SPW Hydrométrie's terms](providers/be_wal.md#terms-and-citation) require attribution
  (`Sources des données : Service public de Wallonie` or `Sources des données : SPW`),
  permit free end-user download without credentials, and require SPW authorization for
  third-party redistribution or commercial diffusion.

See the [API reference](reference.md#metadata) for the function contracts of
`metadata`, `metadata_by_provider`, and `metadata_fields`.
