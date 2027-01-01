## Supported physical query values

These library-wide values apply to `find` and `pick`, including result views. `quantity` and `statistic` matching is exact and case-sensitive. A supported value need not be available at every provider or station.

| Filter | Supported values |
| --- | --- |
| `quantity` | `discharge`, `stage`, `temperature` |
| `statistic` | `mean`, `min`, `max`, `instantaneous` |
| `frequency` | Positive whole-number ISO 8601 duration in one family, reduced within that family (for example `PT15M`, `PT1H`, `P1D`, `P1W`, `P1M`, `P1Y`) |

`frequency` accepts positive whole-number ISO 8601 durations across three disjoint families: elapsed time (`PT...H`/`M`/`S`), calendar weeks and days (`P...W`/`D`), and calendar years and months (`P...Y`/`M`). Inputs reduce within their own family to the largest exact single unit (`PT60M` becomes `PT1H`, `P7D` becomes `P1W`, `P12M` becomes `P1Y`). Family boundaries stay distinct (`P1D` is distinct from `PT24H`, `P1W` from `PT168H`, and `P1Y` from `P365D`). Legacy aliases such as `"daily"`, negative or fractional durations, zero durations, and cross-family mixed durations raise `ValueError`.

## Frame schemas

### Series inspection frame

| Column | Polars dtype |
| --- | --- |
| `provider_id` | `String` |
| `station_id` | `String` |
| `product_id` | `String` |
| `series_id` | `String` |
| `facts_id` | `String` |
| `identity_namespace` | `String` |
| `published_id` | `String` |
| `description` | `String` |
| `identity_origin` | `String` |
| `variant` | `String` |
| `requested_variants` | `List(String)` |
| `requested_series_ids` | `List(String)` |
| `requested_selector_kind` | `String` |
| `requested_selector_value` | `String` |
| `physical_match` | `String` |
| `admission` | `String` |
| `admission_reason` | `String` |
| `source_unit` | `String` |
| `source_unit_state` | `String` |
| `source_unit_evidence` | `List(String)` |
| `normalized_unit` | `String` |
| `identity_evidence` | `List(String)` |
| `unit` | `String` |
| `quantity` | `String` |
| `frequency` | `String` |
| `statistic` | `String` |
| `temporal_support` | `String` |
| `day_definition` | `String` |
| `timestamp_anchor` | `String` |
| `time_zone` | `String` |
| `vertical_reference` | `String` |
| `vertical_datum` | `String` |
| `quantity_state` | `String` |
| `frequency_state` | `String` |
| `statistic_state` | `String` |
| `temporal_support_state` | `String` |
| `day_definition_state` | `String` |
| `timestamp_anchor_state` | `String` |
| `time_zone_state` | `String` |
| `vertical_reference_state` | `String` |
| `vertical_datum_state` | `String` |
| `quantity_evidence` | `List(String)` |
| `frequency_evidence` | `List(String)` |
| `statistic_evidence` | `List(String)` |
| `temporal_support_evidence` | `List(String)` |
| `day_definition_evidence` | `List(String)` |
| `timestamp_anchor_evidence` | `List(String)` |
| `time_zone_evidence` | `List(String)` |
| `vertical_reference_evidence` | `List(String)` |
| `vertical_datum_evidence` | `List(String)` |
| `inventory_ids` | `List(String)` |
| `inventory_scope` | `List(String)` |
| `inventory_windows` | `List(String)` |
| `outcome_windows` | `List(String)` |
| `inventory_vintage` | `List(String)` |
| `inventory_status` | `List(String)` |
| `outcomes` | `List(String)` |
| `outcome_reasons` | `List(String)` |

Identity and facts are separate. Nullable facts carry explicit evidence states; admission and inventory are not completeness scores. Use to_bundle for lossless exports.

### Station metadata core

| Column | Polars dtype |
| --- | --- |
| `provider_id` | `String` |
| `station_id` | `String` |
| `station_name` | `String` |
| `water_body_name` | `String` |
| `latitude` | `Float64` |
| `longitude` | `Float64` |
| `crs` | `String` |
| `drainage_area_km2` | `Float64` |
| `elevation_m` | `Float64` |
| `elevation_datum` | `String` |

### Station metadata fields

| Column | Polars dtype |
| --- | --- |
| `provider_id` | `String` |
| `column` | `String` |
| `source_field` | `String` |
| `core_column` | `String` |
| `in_extra` | `Boolean` |
| `dtype` | `String` |
| `source_unit` | `String` |
| `datum` | `String` |
| `datum_column` | `String` |
| `source_scope` | `String` |
| `support_fact` | `String` |
| `datum_support_fact` | `String` |
| `description` | `String` |
| `reference_url` | `String` |

See `metadata` and `metadata_fields` above and [station metadata](station-metadata.md) for core harmonization, native extra columns and field provenance.

### Observation frame

| Column | Polars dtype |
| --- | --- |
| `time` | `Datetime(time_unit='us', time_zone=None)` |
| `time_zone` | `String` |
| `station_id` | `String` |
| `product_id` | `String` |
| `series_id` | `String` |
| `facts_id` | `String` |
| `quantity` | `String` |
| `source_unit` | `String` |
| `unit` | `String` |
| `value` | `Float64` |

Only value is nullable. Time precision can vary while remaining Datetime. The zone belongs to each row, not the timestamp dtype. See `ObservationResult` above for units and meanings.

### Annotation catalog frame

| Column | Polars dtype |
| --- | --- |
| `scope` | `String` |
| `schema` | `String` |
| `name` | `String` |
| `dtype` | `String` |
| `row_count` | `Int64` |
| `unmeasured_count` | `Int64` |
| `description` | `String` |
| `reference_url` | `String` |

Returned by `annotations(value)` when `schema` is omitted. `unmeasured_count` counts observation-grain source slots with `measured=False`; series-grain rows report `0`.


## Shipped software capabilities

The table uses the built-in manifest and declarations, not source probes. Credential names list declared required and optional environment variables; this table is not a readiness or successful-access test. Bulk retrieval needs explicit `download()` consent before a store exists.

Counts describe packaged inventory accounting only. They do not establish countrywide completeness, continuous history or present-day source access. Pair counts describe access routes, not concrete source-series counts or admission. See the [provider handoff](index.md#river-data-and-where-to-find-them) for ownership and coverage qualifications.

| Provider | Observation kind | Credential variables | Stations | Available pairs | Unknown pairs | Unavailable pairs |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| `ar_ina` | live | none | 829 | 2611 | 8166 | 0 |
| `ar_snih` | live | none | 778 | 3665 | 3337 | 0 |
| `at_ehyd` | live | none | 746 | 4837 | 3369 | 0 |
| `au_bom` | live | none | 8120 | 94412 | 51748 | 0 |
| `ba_fhmzbih` | live | none | 60 | 132 | 48 | 0 |
| `be_hic` | live | none | 259 | 893 | 0 | 1956 |
| `be_vmm` | live | none | 1333 | 14853 | 0 | 82456 |
| `be_wal` | live | none | 338 | 8198 | 0 | 12758 |
| `bg_nimh` | live | none | 68 | 136 | 0 | 0 |
| `br_ana` | live | `ANA_IDENTIFICADOR`, `ANA_SENHA` | 17914 | 6 | 107478 | 0 |
| `ca_eccc` | bulk store | none | 8057 | 0 | 16114 | 0 |
| `ch_foen` | live | none | 1341 | 7008 | 41268 | 0 |
| `cl_dga` | bulk store | none | 784 | 1568 | 0 | 0 |
| `co_ideam` | live | none | 1372 | 19690 | 0 | 7750 |
| `cz_chmi` | live | none | 831 | 0 | 4155 | 0 |
| `de_bayern` | live | none | 593 | 4940 | 2176 | 0 |
| `de_berlin` | live | none | 118 | 0 | 918 | 0 |
| `de_bw` | live | none | 255 | 490 | 530 | 0 |
| `de_niwis` | live | none | 395 | 785 | 5 | 0 |
| `de_nrw` | bulk store | none | 251 | 489 | 0 | 13 |
| `de_pegelonline` | live | none | 764 | 1098 | 2722 | 0 |
| `de_rlp` | live | none | 138 | 501 | 51 | 0 |
| `de_sh` | live | none | 514 | 0 | 735 | 0 |
| `dk_vanda` | live | none | 1565 | 1733 | 2962 | 0 |
| `ee_est` | live | none | 60 | 1032 | 0 | 48 |
| `es_aca` | live | none | 91 | 310 | 0 | 0 |
| `es_cedex` | bulk store | none | 1508 | 2832 | 0 | 184 |
| `fi_syke` | live | none | 2543 | 2543 | 5086 | 0 |
| `fr_hubeau` | live | none | 7347 | 15283 | 5014 | 0 |
| `fr_hydroportail` | live | none | 6409 | 59 | 12759 | 0 |
| `ie_opw` | live | none | 385 | 3788 | 0 | 832 |
| `il_iwa` | live | none | 459 | 1024 | 1271 | 0 |
| `is_imo` | live | none | 67 | 187 | 0 | 11 |
| `it_arpae` | live | none | 380 | 525 | 0 | 0 |
| `it_bolzano` | live | none | 55 | 150 | 0 | 0 |
| `it_lombardia` | live | `IT_LOMBARDIA_APP_TOKEN` (optional) | 80 | 219 | 11 | 0 |
| `it_piemonte` | live | none | 144 | 1334 | 0 | 0 |
| `it_sir` | live | none | 223 | 6 | 364 | 0 |
| `it_umbria` | bulk store | none | 52 | 285 | 0 | 0 |
| `lt_lhmt` | live | none | 97 | 0 | 194 | 0 |
| `lv_lvgmc` | live | none | 74 | 137 | 11 | 0 |
| `nl_rws` | live | none | 689 | 911 | 4601 | 0 |
| `no_nve` | live | `NVE_API_KEY` | 4902 | 14847 | 0 | 29271 |
| `pa_acp` | catalogue-only | none | 14 | 0 | 34 | 0 |
| `pe_senamhi` | live | none | 771 | 1170 | 10395 | 0 |
| `pl_imgw` | bulk store | none | 1301 | 0 | 3903 | 0 |
| `se_smhi` | live | none | 878 | 7 | 2005 | 0 |
| `si_arso` | live | none | 619 | 5628 | 0 | 5514 |
| `th_thaiwater` | live | none | 825 | 1096 | 554 | 0 |
| `uk_ea` | live | none | 2984 | 0 | 12502 | 0 |
| `uk_nrfa` | live | none | 1604 | 9052 | 0 | 0 |
| `us_usgs` | live | `USGS_API_KEY` (optional) | 29625 | 63469 | 0 | 114281 |
| `za_iucma` | live | none | 48 | 100 | 0 | 0 |

### Packaged access coordinates

Access coordinates and declared units come from products.parquet. These are internal routes, not public physical filters or scientific authority. A provider listing a route does not imply that every station offers it. Use physical filters in `find` and inspect `series` for admission, units and facts. A product route does not select a preferred source variant.

| Provider | Product | Canonical unit |
| --- | --- | --- |
| `ar_ina` | `discharge_daily_mean` | `m3/s` |
| `ar_ina` | `discharge_instantaneous` | `m3/s` |
| `ar_ina` | `discharge_monthly_max` | `m3/s` |
| `ar_ina` | `discharge_monthly_mean` | `m3/s` |
| `ar_ina` | `discharge_monthly_min` | `m3/s` |
| `ar_ina` | `stage_4hourly` | `m` |
| `ar_ina` | `stage_daily_mean` | `m` |
| `ar_ina` | `stage_hourly` | `m` |
| `ar_ina` | `stage_instantaneous` | `m` |
| `ar_ina` | `stage_monthly_max` | `m` |
| `ar_ina` | `stage_monthly_mean` | `m` |
| `ar_ina` | `stage_monthly_min` | `m` |
| `ar_ina` | `stage_weekly_mean` | `m` |
| `ar_snih` | `discharge_annual_max_daily_mean` | `m3/s` |
| `ar_snih` | `discharge_annual_min_daily_mean` | `m3/s` |
| `ar_snih` | `discharge_daily_max_instantaneous` | `m3/s` |
| `ar_snih` | `discharge_daily_mean` | `m3/s` |
| `ar_snih` | `discharge_daily_min_instantaneous` | `m3/s` |
| `ar_snih` | `discharge_monthly_mean` | `m3/s` |
| `ar_snih` | `stage` | `m` |
| `ar_snih` | `stage_telemetry_raw` | `m` |
| `ar_snih` | `water_temperature` | `degC` |
| `at_ehyd` | `owf_abfl_monatsmaxima` | `m3/s` |
| `at_ehyd` | `owf_abfl_monatsminima` | `m3/s` |
| `at_ehyd` | `owf_abfl_tagesmittel` | `m3/s` |
| `at_ehyd` | `owf_wasserst_monatsmaxima` | `m` |
| `at_ehyd` | `owf_wasserst_monatsminima` | `m` |
| `at_ehyd` | `owf_wasserst_tagesmittel` | `m` |
| `at_ehyd` | `owf_wassertemp_monatsmittel` | `degC` |
| `at_ehyd` | `pegel_bgis_abfluss` | `m3/s` |
| `at_ehyd` | `pegel_bgis_wasserstand` | `m` |
| `at_ehyd` | `pegel_longterm_abfluss` | `m3/s` |
| `at_ehyd` | `pegel_longterm_wasserstand` | `m` |
| `au_bom` | `discharge_daily_max` | `m3/s` |
| `au_bom` | `discharge_daily_mean_09hr` | `m3/s` |
| `au_bom` | `discharge_daily_mean_24hr` | `m3/s` |
| `au_bom` | `discharge_daily_min` | `m3/s` |
| `au_bom` | `discharge_hourly_mean` | `m3/s` |
| `au_bom` | `discharge_monthly_mean` | `m3/s` |
| `au_bom` | `discharge_yearly_mean` | `m3/s` |
| `au_bom` | `stage_daily_max` | `m` |
| `au_bom` | `stage_daily_mean` | `m` |
| `au_bom` | `stage_daily_min` | `m` |
| `au_bom` | `stage_hourly_mean` | `m` |
| `au_bom` | `stage_monthly_mean` | `m` |
| `au_bom` | `stage_yearly_mean` | `m` |
| `au_bom` | `water_temperature_daily_max` | `degC` |
| `au_bom` | `water_temperature_daily_mean` | `degC` |
| `au_bom` | `water_temperature_daily_min` | `degC` |
| `au_bom` | `water_temperature_monthly_mean` | `degC` |
| `au_bom` | `water_temperature_yearly_mean` | `degC` |
| `ba_fhmzbih` | `discharge_reported` | `m3/s` |
| `ba_fhmzbih` | `stage_reported` | `m` |
| `ba_fhmzbih` | `water_temperature_reported` | `degC` |
| `be_hic` | `discharge_daily_mean` | `m3/s` |
| `be_hic` | `discharge_high_resolution` | `m3/s` |
| `be_hic` | `discharge_hourly_mean` | `m3/s` |
| `be_hic` | `stage_daily_mean` | `m` |
| `be_hic` | `stage_high_resolution` | `m` |
| `be_hic` | `stage_hourly_mean` | `m` |
| `be_hic` | `stage_tidal_10min` | `m` |
| `be_hic` | `stage_tidal_high` | `m` |
| `be_hic` | `stage_tidal_high_low` | `m` |
| `be_hic` | `stage_tidal_low` | `m` |
| `be_hic` | `water_temperature_high_resolution` | `degC` |
| `be_vmm` | `discharge_15min` | `m3/s` |
| `be_vmm` | `discharge_daily_max` | `m3/s` |
| `be_vmm` | `discharge_daily_mean` | `m3/s` |
| `be_vmm` | `discharge_daily_min` | `m3/s` |
| `be_vmm` | `discharge_historical_hourly` | `m3/s` |
| `be_vmm` | `discharge_hourly` | `m3/s` |
| `be_vmm` | `discharge_hydrological_yearly_max` | `m3/s` |
| `be_vmm` | `discharge_hydrological_yearly_mean` | `m3/s` |
| `be_vmm` | `discharge_hydrological_yearly_min` | `m3/s` |
| `be_vmm` | `discharge_monthly_max` | `m3/s` |
| `be_vmm` | `discharge_monthly_mean` | `m3/s` |
| `be_vmm` | `discharge_monthly_min` | `m3/s` |
| `be_vmm` | `discharge_yearly_max` | `m3/s` |
| `be_vmm` | `discharge_yearly_mean` | `m3/s` |
| `be_vmm` | `discharge_yearly_min` | `m3/s` |
| `be_vmm` | `stage_15min` | `m` |
| `be_vmm` | `stage_daily_max` | `m` |
| `be_vmm` | `stage_daily_mean` | `m` |
| `be_vmm` | `stage_daily_min` | `m` |
| `be_vmm` | `stage_downstream_15min` | `m` |
| `be_vmm` | `stage_downstream_daily_max` | `m` |
| `be_vmm` | `stage_downstream_daily_mean` | `m` |
| `be_vmm` | `stage_downstream_daily_min` | `m` |
| `be_vmm` | `stage_downstream_hourly` | `m` |
| `be_vmm` | `stage_downstream_hydrological_yearly_max` | `m` |
| `be_vmm` | `stage_downstream_hydrological_yearly_mean` | `m` |
| `be_vmm` | `stage_downstream_hydrological_yearly_min` | `m` |
| `be_vmm` | `stage_downstream_monthly_max` | `m` |
| `be_vmm` | `stage_downstream_monthly_mean` | `m` |
| `be_vmm` | `stage_downstream_monthly_min` | `m` |
| `be_vmm` | `stage_downstream_yearly_max` | `m` |
| `be_vmm` | `stage_downstream_yearly_mean` | `m` |
| `be_vmm` | `stage_downstream_yearly_min` | `m` |
| `be_vmm` | `stage_historical_daily_mean` | `m` |
| `be_vmm` | `stage_historical_hourly` | `m` |
| `be_vmm` | `stage_hourly` | `m` |
| `be_vmm` | `stage_hydrological_yearly_max` | `m` |
| `be_vmm` | `stage_hydrological_yearly_mean` | `m` |
| `be_vmm` | `stage_hydrological_yearly_min` | `m` |
| `be_vmm` | `stage_monthly_max` | `m` |
| `be_vmm` | `stage_monthly_mean` | `m` |
| `be_vmm` | `stage_monthly_min` | `m` |
| `be_vmm` | `stage_upstream_15min` | `m` |
| `be_vmm` | `stage_upstream_daily_max` | `m` |
| `be_vmm` | `stage_upstream_daily_mean` | `m` |
| `be_vmm` | `stage_upstream_daily_min` | `m` |
| `be_vmm` | `stage_upstream_hourly` | `m` |
| `be_vmm` | `stage_upstream_hydrological_yearly_max` | `m` |
| `be_vmm` | `stage_upstream_hydrological_yearly_mean` | `m` |
| `be_vmm` | `stage_upstream_hydrological_yearly_min` | `m` |
| `be_vmm` | `stage_upstream_monthly_max` | `m` |
| `be_vmm` | `stage_upstream_monthly_mean` | `m` |
| `be_vmm` | `stage_upstream_monthly_min` | `m` |
| `be_vmm` | `stage_upstream_yearly_max` | `m` |
| `be_vmm` | `stage_upstream_yearly_mean` | `m` |
| `be_vmm` | `stage_upstream_yearly_min` | `m` |
| `be_vmm` | `stage_yearly_max` | `m` |
| `be_vmm` | `stage_yearly_mean` | `m` |
| `be_vmm` | `stage_yearly_min` | `m` |
| `be_vmm` | `water_temperature_15min` | `degC` |
| `be_vmm` | `water_temperature_daily_max` | `degC` |
| `be_vmm` | `water_temperature_daily_mean` | `degC` |
| `be_vmm` | `water_temperature_daily_min` | `degC` |
| `be_vmm` | `water_temperature_hourly` | `degC` |
| `be_vmm` | `water_temperature_hydrological_yearly_max` | `degC` |
| `be_vmm` | `water_temperature_hydrological_yearly_mean` | `degC` |
| `be_vmm` | `water_temperature_hydrological_yearly_min` | `degC` |
| `be_vmm` | `water_temperature_monthly_max` | `degC` |
| `be_vmm` | `water_temperature_monthly_mean` | `degC` |
| `be_vmm` | `water_temperature_monthly_min` | `degC` |
| `be_vmm` | `water_temperature_yearly_max` | `degC` |
| `be_vmm` | `water_temperature_yearly_mean` | `degC` |
| `be_vmm` | `water_temperature_yearly_min` | `degC` |
| `be_wal` | `discharge_complete` | `m3/s` |
| `be_wal` | `discharge_daily_max` | `m3/s` |
| `be_wal` | `discharge_daily_mean` | `m3/s` |
| `be_wal` | `discharge_daily_min` | `m3/s` |
| `be_wal` | `discharge_hourly_max` | `m3/s` |
| `be_wal` | `discharge_hourly_mean` | `m3/s` |
| `be_wal` | `discharge_hourly_min` | `m3/s` |
| `be_wal` | `discharge_monthly_max` | `m3/s` |
| `be_wal` | `discharge_monthly_mean` | `m3/s` |
| `be_wal` | `discharge_monthly_min` | `m3/s` |
| `be_wal` | `discharge_ultrasonic_complete` | `m3/s` |
| `be_wal` | `discharge_ultrasonic_daily_max` | `m3/s` |
| `be_wal` | `discharge_ultrasonic_daily_mean` | `m3/s` |
| `be_wal` | `discharge_ultrasonic_daily_min` | `m3/s` |
| `be_wal` | `discharge_ultrasonic_hourly_max` | `m3/s` |
| `be_wal` | `discharge_ultrasonic_hourly_mean` | `m3/s` |
| `be_wal` | `discharge_ultrasonic_hourly_min` | `m3/s` |
| `be_wal` | `discharge_ultrasonic_monthly_max` | `m3/s` |
| `be_wal` | `discharge_ultrasonic_monthly_mean` | `m3/s` |
| `be_wal` | `discharge_ultrasonic_monthly_min` | `m3/s` |
| `be_wal` | `discharge_ultrasonic_yearly_max` | `m3/s` |
| `be_wal` | `discharge_ultrasonic_yearly_mean` | `m3/s` |
| `be_wal` | `discharge_ultrasonic_yearly_min` | `m3/s` |
| `be_wal` | `discharge_yearly_max` | `m3/s` |
| `be_wal` | `discharge_yearly_mean` | `m3/s` |
| `be_wal` | `discharge_yearly_min` | `m3/s` |
| `be_wal` | `stage_absolute_complete` | `m` |
| `be_wal` | `stage_absolute_daily_max` | `m` |
| `be_wal` | `stage_absolute_daily_mean` | `m` |
| `be_wal` | `stage_absolute_daily_min` | `m` |
| `be_wal` | `stage_absolute_hourly_max` | `m` |
| `be_wal` | `stage_absolute_hourly_mean` | `m` |
| `be_wal` | `stage_absolute_hourly_min` | `m` |
| `be_wal` | `stage_absolute_monthly_max` | `m` |
| `be_wal` | `stage_absolute_monthly_mean` | `m` |
| `be_wal` | `stage_absolute_monthly_min` | `m` |
| `be_wal` | `stage_absolute_yearly_max` | `m` |
| `be_wal` | `stage_absolute_yearly_mean` | `m` |
| `be_wal` | `stage_absolute_yearly_min` | `m` |
| `be_wal` | `stage_complete` | `m` |
| `be_wal` | `stage_daily_max` | `m` |
| `be_wal` | `stage_daily_mean` | `m` |
| `be_wal` | `stage_daily_min` | `m` |
| `be_wal` | `stage_hourly_max` | `m` |
| `be_wal` | `stage_hourly_mean` | `m` |
| `be_wal` | `stage_hourly_min` | `m` |
| `be_wal` | `stage_monthly_max` | `m` |
| `be_wal` | `stage_monthly_mean` | `m` |
| `be_wal` | `stage_monthly_min` | `m` |
| `be_wal` | `stage_yearly_max` | `m` |
| `be_wal` | `stage_yearly_mean` | `m` |
| `be_wal` | `stage_yearly_min` | `m` |
| `be_wal` | `water_temperature_complete` | `degC` |
| `be_wal` | `water_temperature_daily_max` | `degC` |
| `be_wal` | `water_temperature_daily_mean` | `degC` |
| `be_wal` | `water_temperature_daily_min` | `degC` |
| `be_wal` | `water_temperature_hourly_max` | `degC` |
| `be_wal` | `water_temperature_hourly_mean` | `degC` |
| `be_wal` | `water_temperature_hourly_min` | `degC` |
| `be_wal` | `water_temperature_monthly_max` | `degC` |
| `be_wal` | `water_temperature_monthly_mean` | `degC` |
| `be_wal` | `water_temperature_monthly_min` | `degC` |
| `bg_nimh` | `discharge_daily_instantaneous` | `m3/s` |
| `bg_nimh` | `stage_daily_instantaneous` | `m` |
| `br_ana` | `discharge_daily_mean_bruto` | `m3/s` |
| `br_ana` | `discharge_daily_mean_consistido` | `m3/s` |
| `br_ana` | `discharge_instantaneous` | `m3/s` |
| `br_ana` | `stage_daily_mean_bruto` | `m` |
| `br_ana` | `stage_daily_mean_consistido` | `m` |
| `br_ana` | `stage_instantaneous` | `m` |
| `ca_eccc` | `discharge_daily_mean` | `m3/s` |
| `ca_eccc` | `stage_daily_mean` | `m` |
| `ch_foen` | `discharge_10min_mean` | `m3/s` |
| `ch_foen` | `discharge_1day_max` | `m3/s` |
| `ch_foen` | `discharge_1day_mean` | `m3/s` |
| `ch_foen` | `discharge_1day_min` | `m3/s` |
| `ch_foen` | `discharge_1hour_mean` | `m3/s` |
| `ch_foen` | `discharge_1month_max` | `m3/s` |
| `ch_foen` | `discharge_1month_mean` | `m3/s` |
| `ch_foen` | `discharge_1month_min` | `m3/s` |
| `ch_foen` | `discharge_1year_max` | `m3/s` |
| `ch_foen` | `discharge_1year_mean` | `m3/s` |
| `ch_foen` | `discharge_1year_min` | `m3/s` |
| `ch_foen` | `discharge_recent` | `m3/s` |
| `ch_foen` | `stage_10min_mean` | `m` |
| `ch_foen` | `stage_1day_max` | `m` |
| `ch_foen` | `stage_1day_mean` | `m` |
| `ch_foen` | `stage_1day_min` | `m` |
| `ch_foen` | `stage_1hour_mean` | `m` |
| `ch_foen` | `stage_1month_max` | `m` |
| `ch_foen` | `stage_1month_mean` | `m` |
| `ch_foen` | `stage_1month_min` | `m` |
| `ch_foen` | `stage_1year_max` | `m` |
| `ch_foen` | `stage_1year_mean` | `m` |
| `ch_foen` | `stage_1year_min` | `m` |
| `ch_foen` | `stage_recent` | `m` |
| `ch_foen` | `water_temperature_10min_mean` | `degC` |
| `ch_foen` | `water_temperature_1day_max` | `degC` |
| `ch_foen` | `water_temperature_1day_mean` | `degC` |
| `ch_foen` | `water_temperature_1day_min` | `degC` |
| `ch_foen` | `water_temperature_1hour_mean` | `degC` |
| `ch_foen` | `water_temperature_1month_max` | `degC` |
| `ch_foen` | `water_temperature_1month_mean` | `degC` |
| `ch_foen` | `water_temperature_1month_min` | `degC` |
| `ch_foen` | `water_temperature_1year_max` | `degC` |
| `ch_foen` | `water_temperature_1year_mean` | `degC` |
| `ch_foen` | `water_temperature_1year_min` | `degC` |
| `ch_foen` | `water_temperature_recent` | `degC` |
| `cl_dga` | `discharge_daily` | `m3/s` |
| `cl_dga` | `discharge_monthly_mean` | `m3/s` |
| `co_ideam` | `caudal_h` | `m3/s` |
| `co_ideam` | `nivel_h` | `m` |
| `co_ideam` | `nv_media_a` | `m` |
| `co_ideam` | `nv_media_d` | `m` |
| `co_ideam` | `nv_media_m` | `m` |
| `co_ideam` | `nv_mn_a` | `m` |
| `co_ideam` | `nv_mn_d` | `m` |
| `co_ideam` | `nv_mn_m` | `m` |
| `co_ideam` | `nv_mx_a` | `m` |
| `co_ideam` | `nv_mx_d` | `m` |
| `co_ideam` | `nv_mx_m` | `m` |
| `co_ideam` | `q_media_a` | `m3/s` |
| `co_ideam` | `q_media_d` | `m3/s` |
| `co_ideam` | `q_media_m` | `m3/s` |
| `co_ideam` | `q_mn_a` | `m3/s` |
| `co_ideam` | `q_mn_d` | `m3/s` |
| `co_ideam` | `q_mn_m` | `m3/s` |
| `co_ideam` | `q_mx_a` | `m3/s` |
| `co_ideam` | `q_mx_d` | `m3/s` |
| `co_ideam` | `q_mx_m` | `m3/s` |
| `cz_chmi` | `discharge_daily_mean` | `m3/s` |
| `cz_chmi` | `discharge_hourly_mean` | `m3/s` |
| `cz_chmi` | `stage_daily_mean` | `m` |
| `cz_chmi` | `stage_hourly_mean` | `m` |
| `cz_chmi` | `water_temperature_daily_mean` | `degC` |
| `de_bayern` | `discharge_daily_max` | `m3/s` |
| `de_bayern` | `discharge_daily_mean` | `m3/s` |
| `de_bayern` | `discharge_daily_min` | `m3/s` |
| `de_bayern` | `discharge_subdaily` | `m3/s` |
| `de_bayern` | `stage_daily_max` | `m` |
| `de_bayern` | `stage_daily_mean` | `m` |
| `de_bayern` | `stage_daily_min` | `m` |
| `de_bayern` | `stage_subdaily` | `m` |
| `de_bayern` | `temperature_daily_max` | `degC` |
| `de_bayern` | `temperature_daily_mean` | `degC` |
| `de_bayern` | `temperature_daily_min` | `degC` |
| `de_bayern` | `temperature_subdaily` | `degC` |
| `de_berlin` | `discharge_15min` | `m3/s` |
| `de_berlin` | `discharge_daily_mean` | `m3/s` |
| `de_berlin` | `discharge_monthly_max` | `m3/s` |
| `de_berlin` | `discharge_monthly_mean` | `m3/s` |
| `de_berlin` | `discharge_monthly_min` | `m3/s` |
| `de_berlin` | `stage_15min` | `m` |
| `de_berlin` | `stage_daily_mean` | `m` |
| `de_berlin` | `stage_monthly_mean` | `m` |
| `de_berlin` | `water_temperature_15min` | `degC` |
| `de_berlin` | `water_temperature_daily_max` | `degC` |
| `de_berlin` | `water_temperature_daily_mean` | `degC` |
| `de_berlin` | `water_temperature_daily_min` | `degC` |
| `de_berlin` | `water_temperature_monthly_max` | `degC` |
| `de_berlin` | `water_temperature_monthly_mean` | `degC` |
| `de_berlin` | `water_temperature_monthly_min` | `degC` |
| `de_bw` | `15min_discharge` | `m3/s` |
| `de_bw` | `15min_stage` | `m` |
| `de_bw` | `daily_discharge` | `m3/s` |
| `de_bw` | `daily_stage` | `m` |
| `de_niwis` | `abfluss` | `m3/s` |
| `de_niwis` | `wasserstand` | `m` |
| `de_nrw` | `discharge` | `m3/s` |
| `de_nrw` | `stage` | `m` |
| `de_pegelonline` | `Q` | `m3/s` |
| `de_pegelonline` | `TRM` | `cm` |
| `de_pegelonline` | `TRM_WT` | `degC` |
| `de_pegelonline` | `W` | `unknown` |
| `de_pegelonline` | `WT` | `degC` |
| `de_rlp` | `P15_Q` | `m3/s` |
| `de_rlp` | `P15_W` | `m` |
| `de_rlp` | `PTM_Q` | `m3/s` |
| `de_rlp` | `PTM_W` | `m` |
| `de_sh` | `abfluss` | `m3/s` |
| `de_sh` | `wasserstand` | `m` |
| `dk_vanda` | `discharge` | `m3/s` |
| `dk_vanda` | `stage` | `m` |
| `dk_vanda` | `temperature` | `degC` |
| `ee_est` | `discharge_daily_max` | `m3/s` |
| `ee_est` | `discharge_daily_mean` | `m3/s` |
| `ee_est` | `discharge_daily_min` | `m3/s` |
| `ee_est` | `discharge_hourly_max` | `m3/s` |
| `ee_est` | `discharge_hourly_mean` | `m3/s` |
| `ee_est` | `discharge_hourly_min` | `m3/s` |
| `ee_est` | `stage_daily_max` | `m` |
| `ee_est` | `stage_daily_mean` | `m` |
| `ee_est` | `stage_daily_min` | `m` |
| `ee_est` | `stage_hourly_max` | `m` |
| `ee_est` | `stage_hourly_mean` | `m` |
| `ee_est` | `stage_hourly_min` | `m` |
| `ee_est` | `water_temperature_daily_max` | `degC` |
| `ee_est` | `water_temperature_daily_mean` | `degC` |
| `ee_est` | `water_temperature_daily_min` | `degC` |
| `ee_est` | `water_temperature_hourly_max` | `degC` |
| `ee_est` | `water_temperature_hourly_mean` | `degC` |
| `ee_est` | `water_temperature_hourly_min` | `degC` |
| `es_aca` | `5min_discharge` | `m3/s` |
| `es_aca` | `5min_stage` | `m` |
| `es_aca` | `daily_discharge` | `m3/s` |
| `es_aca` | `daily_stage` | `m` |
| `es_cedex` | `altura` | `m` |
| `es_cedex` | `caudal` | `m3/s` |
| `fi_syke` | `discharge_reported` | `m3/s` |
| `fi_syke` | `stage_reported` | `m` |
| `fi_syke` | `water_temperature_reported` | `degC` |
| `fr_hubeau` | `discharge_daily_max` | `m3/s` |
| `fr_hubeau` | `discharge_daily_mean` | `m3/s` |
| `fr_hubeau` | `stage_daily_max` | `m` |
| `fr_hubeau` | `water_temperature_reported` | `degC` |
| `fr_hydroportail` | `discharge_instantaneous` | `m3/s` |
| `fr_hydroportail` | `stage_instantaneous` | `m` |
| `ie_opw` | `discharge_daily_max` | `m3/s` |
| `ie_opw` | `discharge_daily_mean` | `m3/s` |
| `ie_opw` | `discharge_daily_min` | `m3/s` |
| `ie_opw` | `discharge_instantaneous` | `m3/s` |
| `ie_opw` | `stage_daily_max` | `m` |
| `ie_opw` | `stage_daily_mean` | `m` |
| `ie_opw` | `stage_daily_min` | `m` |
| `ie_opw` | `stage_instantaneous` | `m` |
| `ie_opw` | `water_temperature_daily_max` | `degC` |
| `ie_opw` | `water_temperature_daily_mean` | `degC` |
| `ie_opw` | `water_temperature_daily_min` | `degC` |
| `ie_opw` | `water_temperature_instantaneous` | `degC` |
| `il_iwa` | `hidrograph_event_discharge` | `m3/s` |
| `il_iwa` | `hidrograph_event_stage` | `m` |
| `il_iwa` | `level_discharge_daily_discharge` | `m3/s` |
| `il_iwa` | `maxdischarge_annual_peak_discharge` | `m3/s` |
| `il_iwa` | `maxdischarge_annual_peak_stage` | `m` |
| `is_imo` | `Q_U_FULL_SITE` | `m3/s` |
| `is_imo` | `Q_U_FULL_STATION` | `m3/s` |
| `is_imo` | `TWATER_L` | `degC` |
| `is_imo` | `W_L_BR_S` | `m` |
| `is_imo` | `W_L_LB_S` | `m` |
| `is_imo` | `W_L_LB_S1` | `m` |
| `is_imo` | `W_L_LB_S2` | `m` |
| `is_imo` | `W_L_RD` | `m` |
| `is_imo` | `W_L_SK` | `m` |
| `is_imo` | `W_L_SK2` | `m` |
| `is_imo` | `W_U_FULL_STATION` | `m` |
| `it_arpae` | `discharge_daily_mean` | `m3/s` |
| `it_arpae` | `discharge_daily_mean_realtime` | `m3/s` |
| `it_arpae` | `discharge_subdaily_realtime` | `m3/s` |
| `it_arpae` | `stage_daily_noon` | `m` |
| `it_arpae` | `stage_subdaily_telemetry` | `m` |
| `it_arpae` | `water_temperature_subdaily_realtime` | `degC` |
| `it_bolzano` | `Q` | `m3/s` |
| `it_bolzano` | `W` | `m` |
| `it_bolzano` | `WT` | `degC` |
| `it_lombardia` | `discharge_live` | `m3/s` |
| `it_lombardia` | `discharge_validated` | `m3/s` |
| `it_lombardia` | `stage_live` | `m` |
| `it_lombardia` | `stage_validated` | `m` |
| `it_piemonte` | `discharge_annual_max` | `m3/s` |
| `it_piemonte` | `discharge_annual_mean` | `m3/s` |
| `it_piemonte` | `discharge_annual_min` | `m3/s` |
| `it_piemonte` | `discharge_annual_peak` | `m3/s` |
| `it_piemonte` | `discharge_canal_daily_mean` | `m3/s` |
| `it_piemonte` | `discharge_daily_mean` | `m3/s` |
| `it_piemonte` | `discharge_monthly_max` | `m3/s` |
| `it_piemonte` | `discharge_monthly_mean` | `m3/s` |
| `it_piemonte` | `discharge_monthly_min` | `m3/s` |
| `it_piemonte` | `discharge_natural_annual_max` | `m3/s` |
| `it_piemonte` | `discharge_natural_annual_mean` | `m3/s` |
| `it_piemonte` | `discharge_natural_annual_min` | `m3/s` |
| `it_piemonte` | `discharge_natural_daily_mean` | `m3/s` |
| `it_piemonte` | `discharge_natural_monthly_max` | `m3/s` |
| `it_piemonte` | `discharge_natural_monthly_mean` | `m3/s` |
| `it_piemonte` | `discharge_natural_monthly_min` | `m3/s` |
| `it_piemonte` | `discharge_river_annual_max` | `m3/s` |
| `it_piemonte` | `discharge_river_annual_mean` | `m3/s` |
| `it_piemonte` | `discharge_river_annual_min` | `m3/s` |
| `it_piemonte` | `discharge_river_monthly_max` | `m3/s` |
| `it_piemonte` | `discharge_river_monthly_mean` | `m3/s` |
| `it_piemonte` | `discharge_river_monthly_min` | `m3/s` |
| `it_piemonte` | `stage_canal_daily` | `m` |
| `it_piemonte` | `stage_daily` | `m` |
| `it_piemonte` | `stage_hourly_realtime` | `m` |
| `it_sir` | `discharge_daily` | `m3/s` |
| `it_sir` | `stage_daily` | `m` |
| `it_sir` | `stage_daily_historical` | `m` |
| `it_umbria` | `discharge_daily_avgday` | `m3/s` |
| `it_umbria` | `discharge_daily_max` | `m3/s` |
| `it_umbria` | `discharge_daily_min` | `m3/s` |
| `it_umbria` | `stage_daily_avgday` | `m` |
| `it_umbria` | `stage_daily_max` | `m` |
| `it_umbria` | `stage_daily_min` | `m` |
| `lt_lhmt` | `discharge_daily_mean` | `m3/s` |
| `lt_lhmt` | `stage_daily_mean` | `m` |
| `lv_lvgmc` | `stage_hourly_mean` | `m` |
| `lv_lvgmc` | `water_temperature_hourly_mean` | `degC` |
| `nl_rws` | `discharge_m3s_gem24h` | `m3/s` |
| `nl_rws` | `discharge_m3s_nvt` | `m3/s` |
| `nl_rws` | `stage_nap_gem24h` | `m` |
| `nl_rws` | `stage_nap_nvt` | `m` |
| `nl_rws` | `stage_plaatslr_nvt` | `m` |
| `nl_rws` | `stage_taw_nvt` | `m` |
| `nl_rws` | `water_temperature_gem24h` | `degC` |
| `nl_rws` | `water_temperature_nvt` | `degC` |
| `no_nve` | `discharge_daily_mean` | `m3/s` |
| `no_nve` | `discharge_hourly_mean` | `m3/s` |
| `no_nve` | `discharge_instantaneous` | `m3/s` |
| `no_nve` | `stage_daily_mean` | `m` |
| `no_nve` | `stage_hourly_mean` | `m` |
| `no_nve` | `stage_instantaneous` | `m` |
| `no_nve` | `water_temperature_daily_mean` | `degC` |
| `no_nve` | `water_temperature_hourly_mean` | `degC` |
| `no_nve` | `water_temperature_instantaneous` | `degC` |
| `pa_acp` | `discharge_daily_mean` | `m3/s` |
| `pa_acp` | `discharge_monthly_mean` | `m3/s` |
| `pa_acp` | `discharge_subdaily` | `m3/s` |
| `pa_acp` | `stage` | `m` |
| `pa_acp` | `water_temperature` | `degC` |
| `pe_senamhi` | `monthly_archive_n_niv_inst_00` | `m` |
| `pe_senamhi` | `monthly_archive_n_niv_inst_10` | `m` |
| `pe_senamhi` | `monthly_archive_n_nivelagua` | `m` |
| `pe_senamhi` | `monthly_archive_n_nivelmedio` | `m` |
| `pe_senamhi` | `monthly_archive_nivel_del_rio_06h` | `m` |
| `pe_senamhi` | `monthly_archive_nivel_del_rio_10h` | `m` |
| `pe_senamhi` | `monthly_archive_nivel_del_rio_14h` | `m` |
| `pe_senamhi` | `monthly_archive_nivel_del_rio_18h` | `m` |
| `pe_senamhi` | `monthly_archive_nivel_del_rio_promedio` | `m` |
| `pe_senamhi` | `phisis_daily_flow` | `m3/s` |
| `pe_senamhi` | `phisis_daily_level` | `m` |
| `pe_senamhi` | `phisis_daily_level_above_sea_level` | `m` |
| `pe_senamhi` | `phisis_hourly_flow` | `m3/s` |
| `pe_senamhi` | `phisis_hourly_level` | `m` |
| `pe_senamhi` | `phisis_hourly_level_above_sea_level` | `m` |
| `pl_imgw` | `discharge_daily` | `m3/s` |
| `pl_imgw` | `stage_daily` | `m` |
| `pl_imgw` | `water_temperature_daily` | `degC` |
| `se_smhi` | `discharge_15min` | `m3/s` |
| `se_smhi` | `discharge_daily` | `m3/s` |
| `se_smhi` | `discharge_monthly` | `m3/s` |
| `se_smhi` | `water_temperature` | `degC` |
| `si_arso` | `archive_discharge_daily` | `m3/s` |
| `si_arso` | `archive_discharge_monthly_max` | `m3/s` |
| `si_arso` | `archive_discharge_monthly_min` | `m3/s` |
| `si_arso` | `archive_stage_daily` | `m` |
| `si_arso` | `archive_stage_monthly_max` | `m` |
| `si_arso` | `archive_stage_monthly_min` | `m` |
| `si_arso` | `archive_temperature_daily` | `degC` |
| `si_arso` | `archive_temperature_monthly_max` | `degC` |
| `si_arso` | `archive_temperature_monthly_min` | `degC` |
| `si_arso` | `operational_discharge_10min` | `m3/s` |
| `si_arso` | `operational_discharge_30min` | `m3/s` |
| `si_arso` | `operational_discharge_hourly` | `m3/s` |
| `si_arso` | `operational_stage_10min` | `m` |
| `si_arso` | `operational_stage_30min` | `m` |
| `si_arso` | `operational_stage_hourly` | `m` |
| `si_arso` | `operational_temperature_10min` | `degC` |
| `si_arso` | `operational_temperature_30min` | `degC` |
| `si_arso` | `operational_temperature_hourly` | `degC` |
| `th_thaiwater` | `discharge_reported` | `m3/s` |
| `th_thaiwater` | `stage_reported` | `m` |
| `uk_ea` | `discharge_15min_instantaneous` | `m3/s` |
| `uk_ea` | `discharge_daily_max` | `m3/s` |
| `uk_ea` | `discharge_daily_mean` | `m3/s` |
| `uk_ea` | `discharge_daily_min` | `m3/s` |
| `uk_ea` | `stage_15min_instantaneous` | `m` |
| `uk_ea` | `stage_daily_max` | `m` |
| `uk_ea` | `stage_daily_min` | `m` |
| `uk_ea` | `water_temperature_15min_instantaneous` | `degC` |
| `uk_ea` | `water_temperature_daily_max` | `degC` |
| `uk_ea` | `water_temperature_daily_mean` | `degC` |
| `uk_ea` | `water_temperature_daily_min` | `degC` |
| `uk_nrfa` | `amax-flow` | `m3/s` |
| `uk_nrfa` | `amax-stage` | `m` |
| `uk_nrfa` | `gauging-flow` | `m3/s` |
| `uk_nrfa` | `gauging-stage` | `m` |
| `uk_nrfa` | `gdf` | `m3/s` |
| `uk_nrfa` | `gmf` | `m3/s` |
| `uk_nrfa` | `ndf` | `m3/s` |
| `uk_nrfa` | `nmf` | `m3/s` |
| `uk_nrfa` | `pot-flow` | `m3/s` |
| `uk_nrfa` | `pot-stage` | `m` |
| `us_usgs` | `discharge_daily_mean` | `m3/s` |
| `us_usgs` | `discharge_instantaneous` | `m3/s` |
| `us_usgs` | `stage_daily_max` | `m` |
| `us_usgs` | `stage_daily_mean` | `m` |
| `us_usgs` | `stage_daily_min` | `m` |
| `us_usgs` | `stage_instantaneous` | `m` |
| `za_iucma` | `discharge_12min_dws` | `m3/s` |
| `za_iucma` | `discharge_12min_zednet` | `m3/s` |
| `za_iucma` | `discharge_daily_merged` | `m3/s` |
