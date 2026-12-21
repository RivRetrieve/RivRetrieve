# Italy (Piedmont): ARPA Piemonte MeteoIdro

[Documentation index](../README.md) · [Usage](../usage.md)

| | |
|---|---|
| Provider | `it_piemonte` |
| Country | Italy (Piedmont) |
| Published by | Arpa Piemonte (Agenzia Regionale per la Protezione Ambientale del Piemonte), Turin |
| Read from | MeteoIdro REST API (`utility.arpa.piemonte.it/meteoidro/`), Rischi Naturali rolling hourly GeoJSON (`www.arpa.piemonte.it/rischi_naturali/data/tr/idro/`), and Geoportale FLORA/RESBA ArcGIS MapServer (`webgis.arpa.piemonte.it/.../Portate_al_colmo/MapServer`) |
| Quantities | Discharge, stage |
| Stations in the catalogue | 144 stations (1,334 selectable series): 141 MeteoIdro measurement points, 2 real-time-only gauges, and 1 FLORA-only gauge. Availability depends on station, quantity, variant, and period |
| Station metadata | Station name, water-body name, elevation, drainage area (137 of 144 stations), and verbatim multi-scope registry attributes (`meteoidro`, `rischi_naturali`, `flora`) plus `source_scopes` in `extra=True`. See [Fields by provider](../station-metadata.md#fields-by-provider) |
| Credentials | None |
| Request policy | No published numeric rate limit (separate pacing across `meteoidro`, `rischi_naturali`, and `webgis_flora`). Inspect with `rr.policy("it_piemonte")`; see [Policies by provider](../request-policies.md#policies-by-provider) |
| Licence stated by Arpa Piemonte | Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0); mandatory attribution (`Fonte: Arpa Piemonte - www.arpa.piemonte.it`, and `Arpa Piemonte - Geoportale` for FLORA) |
| Agency documentation | [Arpa Piemonte Open Data](https://www.arpa.piemonte.it/scheda-informativa/open-data), [MeteoIdro API documentation](https://utility.arpa.piemonte.it/docs/), [Legal notices (CC BY 4.0)](https://www.arpa.piemonte.it/note-legali), [Hydrological historical data guide (PDF)](https://www.arpa.piemonte.it/rischi_naturali/document/Guida_alla_lettura_dati_idrologici_-_Banca_Dati_Storica.pdf), [Meteorological historical data guide (PDF)](https://www.arpa.piemonte.it/rischi_naturali/document/Guida_alla_lettura_dati_meteo_-_Banca_Dati_Storica.pdf), [Real-time data guide (PDF)](https://www.arpa.piemonte.it/rischi_naturali/document/Guida_alla_lettura_dei_dati_dati_in_tempo_reale.pdf), [Portate al colmo (FLORA/RESBA)](https://www.arpa.piemonte.it/dato/portate-al-colmo) |

Retrieve the validated 2020 daily mean discharge record at station `PIE-001058-900`,
Carignano on the Po:

```python
import rivretrieve as rr

selection = rr.find(
    provider="it_piemonte",
    station="PIE-001058-900",
    quantity="discharge",
    variant="discharge_daily_mean",
)

result = rr.fetch(selection, start="2020-01-01", end="2020-12-31", cache="bypass")

preview = result.data.select("time", "time_zone", "value", "unit").head(3)
print(preview.write_csv(), end="")

print(result.data.height)
print(result.issues)
print(rr.series(result, annotations=True)["validation_status"].to_list())
```

Output:

```text
time,time_zone,value,unit
2020-01-01T00:00:00.000000,unknown,82.254,m3/s
2020-01-02T00:00:00.000000,unknown,80.138,m3/s
2020-01-03T00:00:00.000000,unknown,78.849,m3/s
366
()
['manually_validated_annual_archive']
```

The request returns 366 validated daily mean discharges in `m3/s` across leap year
2020, with `time_zone="unknown"` because Arpa Piemonte's hydrological reading guide
does not state the UTC or local-time boundary of daily hydrological records (see
[Time, vertical reference, and availability limits](#time-vertical-reference-and-availability-limits)).
`rr.series(result, annotations=True)` exposes `validation_status`, `source_endpoint`,
`source_parameter`, `diversion_role`, `station_code`, `gauge_zero_m`,
`has_datum_shift_note`, and `weir_backwater_note` from `it_piemonte.series`. The
empty tuple `()` in `result.issues` indicates no transport, parsing, or gap issues.
Attribution is required whenever using Arpa Piemonte data; see
[Terms and citation](#terms-and-citation).

`cache="bypass"`, the default for live `rr.fetch` calls, requests Arpa Piemonte
directly without reading or writing a local cache. Passing `cache="reuse"` stores
downloaded historical intervals locally so repeated queries within the cached span
avoid re-downloading; for rolling real-time stage, RivRetrieve records
observation-level coverage and keeps times outside the snapshot unresolved. Pass
`cache="refresh"` to fetch cached intervals again. This output was checked against a
live call on 2026-12-18. See [Usage](../usage.md) for selection options and result
handling.

## Who measures, and who publishes

**Arpa Piemonte** (*Agenzia Regionale per la Protezione Ambientale del Piemonte*)
operates the regional hydrometric monitoring network (*Rete idrometrica regionale*)
and publishes its validated hydrological archive (*Banca Dati Storica*) through the
MeteoIdro REST API, updated annually in July (currently covering `1995-01-01` through
`2025-12-31`). Arpa Piemonte also publishes rolling hourly telemetry GeoJSON files
under `rischi_naturali/data/tr/` and the historical **FLORA/RESBA** annual maximum
instantaneous flood peak table (`Portate_al_colmo`, `1926` to `2022`) on its
Geoportale.

No API key or registration is required. RivRetrieve filters the packaged catalogue
offline and fetches observations on demand across Arpa Piemonte's three upstream
services (`it_piemonte.meteoidro`, `it_piemonte.rischi_naturali`, and
`it_piemonte.webgis_flora`). Inspect effective request settings offline with
`rr.policy("it_piemonte")` (see [Request policies](../request-policies.md)):

```python
station = rr.find(provider="it_piemonte", station="PIE-001058-900")
series_table = rr.series(station)
station_info = rr.metadata(station)
request_policy = rr.policy("it_piemonte")
```

Note that `utility.arpa.piemonte.it/robots.txt` sets `Disallow: /` alongside an
`X-Robots-Tag: noindex` header, while Arpa Piemonte's official
[Open Data page](https://www.arpa.piemonte.it/scheda-informativa/open-data)
publishes the MeteoIdro API as free and machine-to-machine readable and links
directly to its Swagger documentation.

The packaged `it_piemonte` catalogue contains **144 stations** (`EPSG:4326`, 1,334
selectable series) keyed by Arpa Piemonte's canonical `PIE-NNNNNN-NNN` measurement
point identifier (`id_punto_misura`):

- **141 MeteoIdro measurement points** (`punti_misura_idro`), retained as published:
  - **4 lake-level gauges** (`IDRO` stage only, no discharge or drainage area):
    `PIE-001050-900` (Candia Lago), `PIE-001196-900` (Piverone Lago),
    `PIE-003110-900` (Omegna Lago d'Orta), and `PIE-003156-900` (Pallanza Lago
    Maggiore).
  - **8 historical precursor stations** (`6` labelled `Q.A.` and `2` labelled `FINO`,
    such as `PIE-001058-700` Carignano Po `1995` to `1995` alongside
    `PIE-001058-900`), kept separate from their successor stations so relocated or
    re-datummed series are never merged silently.
  - **5 cross-border Po-basin gauges** published directly by Arpa Piemonte in Liguria
    and Lombardy: `PIE-009040-900` (SV), `PIE-009048-900` (SV), `PIE-010027-900` (GE),
    `PIE-010061-900` (GE), and `PIE-018107-700` (PV).
- **2 real-time-only gauges** present in `rischi_naturali/data/tr/sensors.geojson`
  with an active `idro` sensor and absent from `punti_misura_idro`:
  `PIE-001292-900` (Venaria Ceronda) and `PIE-005005-902` (Asti Versa).
- **1 FLORA-only gauge** present in `Portate_al_colmo/MapServer/0` and absent from
  both MeteoIdro and the real-time sensor file: `PIE-006037-700` (Orba a
  Casalcermelli, `1997` to `2021`, `discharge_annual_peak` only).
- **Shared `codice_stazione` warning:** Arpa Piemonte assigns the same short
  `codice_stazione` (`"413"`) to two distinct measurement points (`PIE-002016-900`
  and `PIE-002016-901`). Always select stations by their unique `PIE-NNNNNN-NNN`
  `station_id`.

## What you can retrieve

Arpa Piemonte publishes hydrological observations across four upstream routes
(`1,334` selectable series across `25` variants):

1. **Validated daily archive (`dati_giornalieri_idro`, `1995-01-01` to `2025-12-31`):**
   Daily river or lake stage (`141` stations), daily mean river discharge (`135`
   stations), and paired irrigation-diversion columns (`7` stations each). The server
   enforces a fixed page size of 366 rows and ignores `page_size` and `limit` query
   parameters. Co-requested daily products for the same station share one HTTP
   request per window.
2. **Rolling hourly real-time stage (`rischi_naturali/data/tr/idro/{id9}.geojson`):**
   Automatically validated hourly instantaneous stage for `115` stations (`113`
   MeteoIdro stations plus the `2` real-time-only stations), keeping roughly the
   latest 7 days at the top of each UTC hour and refreshed every 15 minutes. Five
   stations listed in `sensors.geojson` are absent from the summary file
   `idro/sensors.json` (`PIE-001032-901`, `PIE-002108-700`, `PIE-004003-900`,
   `PIE-004213-900`, `PIE-010027-900`); their individual `.geojson` files remain
   reachable, though some hold older stale snapshots (for example `PIE-001032-901`
   ended `2026-07-06T12:00Z` on 2026-12-18).
3. **Validated monthly and annual discharge summaries (`dati_mensili_idro`, `1995` to `2025`):**
   Monthly (`P1M`) and calendar-year (`P1Y`, from `val_anno`) mean (`QMED`, code `53`),
   maximum (`QMAX`, code `31`), and minimum (`QMIN`, code `72`) of daily mean
   discharge in `m3/s`. RivRetrieve exposes `PORTATA`, `PORT_FIU`, and `PORT_NAT` as
   separate variants and requests one station per call so responses stay within a
   single 366-row page (unfiltered pagination on `dati_mensili_idro` omits stable
   ordering on the server and can drop rows). Co-requested monthly and annual
   variants for the same station share one HTTP request.
4. **Annual maximum instantaneous flood peaks (`Portate_al_colmo/MapServer/2`, `1926` to `2022`):**
   Published FLORA/RESBA `q_colmo` peak discharges in `m3/s` for `87` stations
   (for example back to `1926` at `PIE-002025-900` Sesia a Campertogno and
   `PIE-006105-700` Tanaro a Montecastello). The ArcGIS service caps responses at
   2,000 records per page. Note that `q_colmo` is an instantaneous flood peak and
   differs from `discharge_annual_max` (`QMAX` `val_anno`), which is the maximum of
   daily means (at Carignano `PIE-001058-900` in 2020, `discharge_annual_peak` is
   `680.0 m3/s` while `discharge_annual_max` is `503.0 m3/s` and the maximum daily
   mean is `502.944 m3/s`).

| Quantity filter | Source field / `variant` | Frequency | Statistic | Source unit | Returned unit |
|---|---|---|---|---|---|
| `discharge` | `discharge_daily_mean` (`dati_giornalieri_idro:portatamedia`, `135` stations) | `P1D` | Mean | `M**3/S` | `m3/s` |
| `discharge` | `discharge_canal_daily_mean` (`dati_giornalieri_idro:portatamedia1`, `7` stations) | `P1D` | Mean | `M**3/S` | `m3/s` |
| `discharge` | `discharge_natural_daily_mean` (`dati_giornalieri_idro:portatamediat`, `7` stations) | `P1D` | Mean | `M**3/S` | `m3/s` |
| `stage` | `stage_daily` (`dati_giornalieri_idro:livellomedio`, `141` stations) | `P1D` | Unknown | `M` | `m` |
| `stage` | `stage_canal_daily` (`dati_giornalieri_idro:livellomedio1`, `7` stations) | `P1D` | Unknown | `M` | `m` |
| `stage` | `stage_hourly_realtime` (`rischi_naturali/data/tr/idro`, `115` stations) | `PT1H` | Instantaneous | `M` | `m` |
| `discharge` | `discharge_monthly_mean` (`dati_mensili_idro:PORTATA:53:month`, `131` stations) | `P1M` | Mean | `M**3/S` | `m3/s` |
| `discharge` | `discharge_monthly_max` (`dati_mensili_idro:PORTATA:31:month`, `131` stations) | `P1M` | Max | `M**3/S` | `m3/s` |
| `discharge` | `discharge_monthly_min` (`dati_mensili_idro:PORTATA:72:month`, `131` stations) | `P1M` | Min | `M**3/S` | `m3/s` |
| `discharge` | `discharge_river_monthly_mean` (`dati_mensili_idro:PORT_FIU:53:month`, `4` stations) | `P1M` | Mean | `M**3/S` | `m3/s` |
| `discharge` | `discharge_river_monthly_max` (`dati_mensili_idro:PORT_FIU:31:month`, `4` stations) | `P1M` | Max | `M**3/S` | `m3/s` |
| `discharge` | `discharge_river_monthly_min` (`dati_mensili_idro:PORT_FIU:72:month`, `4` stations) | `P1M` | Min | `M**3/S` | `m3/s` |
| `discharge` | `discharge_natural_monthly_mean` (`dati_mensili_idro:PORT_NAT:53:month`, `7` stations) | `P1M` | Mean | `M**3/S` | `m3/s` |
| `discharge` | `discharge_natural_monthly_max` (`dati_mensili_idro:PORT_NAT:31:month`, `7` stations) | `P1M` | Max | `M**3/S` | `m3/s` |
| `discharge` | `discharge_natural_monthly_min` (`dati_mensili_idro:PORT_NAT:72:month`, `7` stations) | `P1M` | Min | `M**3/S` | `m3/s` |
| `discharge` | `discharge_annual_mean` (`dati_mensili_idro:PORTATA:53:val_anno`, `126` stations) | `P1Y` | Mean | `M**3/S` | `m3/s` |
| `discharge` | `discharge_annual_max` (`dati_mensili_idro:PORTATA:31:val_anno`, `126` stations) | `P1Y` | Max | `M**3/S` | `m3/s` |
| `discharge` | `discharge_annual_min` (`dati_mensili_idro:PORTATA:72:val_anno`, `126` stations) | `P1Y` | Min | `M**3/S` | `m3/s` |
| `discharge` | `discharge_river_annual_mean` (`dati_mensili_idro:PORT_FIU:53:val_anno`, `4` stations) | `P1Y` | Mean | `M**3/S` | `m3/s` |
| `discharge` | `discharge_river_annual_max` (`dati_mensili_idro:PORT_FIU:31:val_anno`, `4` stations) | `P1Y` | Max | `M**3/S` | `m3/s` |
| `discharge` | `discharge_river_annual_min` (`dati_mensili_idro:PORT_FIU:72:val_anno`, `4` stations) | `P1Y` | Min | `M**3/S` | `m3/s` |
| `discharge` | `discharge_natural_annual_mean` (`dati_mensili_idro:PORT_NAT:53:val_anno`, `6` stations) | `P1Y` | Mean | `M**3/S` | `m3/s` |
| `discharge` | `discharge_natural_annual_max` (`dati_mensili_idro:PORT_NAT:31:val_anno`, `7` stations) | `P1Y` | Max | `M**3/S` | `m3/s` |
| `discharge` | `discharge_natural_annual_min` (`dati_mensili_idro:PORT_NAT:72:val_anno`, `6` stations) | `P1Y` | Min | `M**3/S` | `m3/s` |
| `discharge` | `discharge_annual_peak` (`Portate_al_colmo/MapServer/2:q_colmo`, `87` stations) | `P1Y` | Max | `M**3/S` | `m3/s` |

### Irrigation-diversion stations and `PORT_FIU`

At seven measurement points paired with an irrigation-diversion canal
(`PIE-001066-900` Spineto Orco, `PIE-002016-901` Borgosesia Sesia,
`PIE-004197-900` Rossana Varaita, `PIE-006012-700` Basaluzzo Orba,
`PIE-006043-700` Cassine Bormida Q.A., `PIE-006043-900` Cassine Bormida, and
`PIE-018107-700` Palestro Sesia), Arpa Piemonte publishes up to three daily discharge
columns (`portatamedia` in-channel net of the canal withdrawal, `portatamedia1`
diversion canal, and `portatamediat` reconstructed natural sum of river plus canal)
and two daily stage columns (`livellomedio` and `livellomedio1`). All distinct
columns are exposed as separate variants, and the `diversion_role` series annotation
identifies each series as `river_net_of_diversion`, `diversion_canal`,
`natural_reconstructed_sum`, or `standard`.

On `dati_mensili_idro`, four non-diversion stations (`PIE-004082-700`,
`PIE-004179-700`, `PIE-005005-900`, and `PIE-006039-901`) publish monthly and annual
summaries under `PORT_FIU` (`discharge_river_*`) starting in 2020 or 2023 in place of
`PORTATA`. RivRetrieve keeps `PORTATA`, `PORT_FIU`, and `PORT_NAT` as separate
variants.

### Excluded upstream quantities and fields

- **Area-normalized runoff and rainfall in `dati_mensili_idro`:** `DEFLUS` and
  `DEFLUS_T` (runoff depth, `mm`), `PORT_S` and `PORT_ST` (specific discharge,
  `l/(s km2)`), `AFF_MET` (basin rainfall, `mm`), and `COEF_D` and `COEF_D_T`
  (runoff coefficient, dimensionless) exist in the upstream API and are outside
  RivRetrieve's scope.
- **Unpopulated groundwater column:** `livfreamedio` appears in the daily response
  schema and contains `null` in all inspected witnesses; it is not exposed.
- **Flow-duration curves and rating curves:** `durate_idrologiche` and
  `scale_deflusso` are outside RivRetrieve's time-series scope.
- **Published `null` values vs absent rows:** MeteoIdro rows frequently carry `null`
  in one column while another column is populated. RivRetrieve preserves published
  `null` values as `null` rows distinct from absent dates and failed requests.

## Source annotations

RivRetrieve preserves Arpa Piemonte's quality strings, validation regimes, and
station-level notes through four declared annotation schemas without altering
`result.data`:

- **Daily observation annotations (`it_piemonte.daily_observations`):**
  - `source_class` (`String`): Verbatim `lclasse` (3 characters) or `pclasse`
    (4 characters) string. The companion meteorological reading guide documents the
    leading validation letter (`A` automatic, `M` manual) and positional characters
    `0` (recorded OK), `*` (recorded uncertain), `Z` (calculated OK), `Y`
    (calculated uncertain), and `X` (not processable). Additional characters observed
    in hydrological records (`E`, `A` in a value slot, `N`, and lowercase `x`) are
    not documented in the hydrological guide and are preserved verbatim without
    interpretation or ranking.
  - `validation_level` (`String`): Leading validation character (`A` or `M`).
  - `value_flag` (`String`): Single positional character for the column's slot
    (`lclasse[1]` for `livellomedio`, `lclasse[2]` for `livellomedio1`, `pclasse[1]`
    for `portatamedia`, `pclasse[2]` for `portatamedia1`, `pclasse[3]` for
    `portatamediat`).
  - `reconstructed_without_stage` (`Boolean`): For `discharge_daily_mean`
    (`portatamedia`), `True` when discharge is non-null while `livellomedio` is
    `null` (footnote `*` of the hydrological reading guide notes that such values
    are reconstructed or estimated from a water balance). `False` when both are
    present; `null` when discharge is `null` or for other variants.
- **Real-time observation annotations (`it_piemonte.realtime_observations`):**
  `valid_type` (`String`, for example `"OK"`) and `flag_type` (`String`, for example
  `"0"`), preserved verbatim.
- **FLORA observation annotations (`it_piemonte.flora_observations`):**
  `return_period_years` (`Float64`), preserving `t_ritorno` verbatim.
- **Series annotations (`it_piemonte.series`):** `validation_status`,
  `source_endpoint`, `source_parameter`, `diversion_role`, `station_code`,
  `gauge_zero_m` (`Float64`, from live `zero_hydrometric` when present on real-time
  responses, otherwise the latest `stazione_idrologica` era),
  `has_datum_shift_note` (`Boolean`, `True` for `27` stations with multi-era
  `zero_idrometrico` changes or a `sensore_idro` note mentioning `zero`), and
  `weir_backwater_note` (`String`, populated for `4` stations affected by a
  downstream movable weir: `PIE-004179-700`, `PIE-005005-900`, `PIE-006003-901`,
  and `PIE-006039-901`).

## Time, vertical reference, and availability limits

- **Time zones and day boundaries:**
  - `stage_hourly_realtime` is published in UTC (`+00:00`) at the top of each hour.
  - Daily (`P1D`), monthly (`P1M`), and annual (`P1Y`) MeteoIdro series and FLORA
    annual peaks are labelled at `00:00:00` with `time_zone="unknown"` and
    `day_definition="unknown"` because the hydrological guide does not specify the
    UTC offset or daily aggregation boundary.
- **Daily stage statistic is unestablished:** Although the API columns are named
  `livellomedio` and `livellomedio1`, the hydrological reading guide omits the word
  `medio` for hydrological stage. RivRetrieve therefore leaves `statistic` as
  `Unknown` (`None`) on `stage_daily` and `stage_canal_daily` and does not match
  them to `statistic="mean"` filters.
- **Calendar-year label and clipping for `P1Y` products:** Monthly series are
  labelled `YYYY-MM-01T00:00:00` and annual series (including `discharge_annual_peak`)
  are labelled `YYYY-01-01T00:00:00`. For FLORA, `YYYY-01-01` identifies the
  calendar year of the flood peak, and is not the date on which the peak occurred.
  Because `P1Y` products clip against `YYYY-01-01T00:00:00`, pass `start="YYYY-01-01"`
  to include year `YYYY` in `rr.fetch`.
- **Stage vertical reference and datum shifts:** Stage products are referenced to
  local `zero_idrometrico` (`vertical_reference="gauge_zero"`), with `vertical_datum`
  unset. Check `has_datum_shift_note` before treating `gauge_zero_m` as constant over
  multi-year records. At two stations (`PIE-002105-900` and `PIE-004185-900`), the
  live real-time `zero_hydrometric` differs numerically from the latest archived
  `stazione_idrologica` `zero_idrometrico`.
- **Annual archive update lag and active-station filter:** MeteoIdro historical data
  is updated once per year in July, and ten active real-time stations end earlier
  than `2025-12-31` in the historical archive (including `PIE-001139-901`, ending
  `2008-12-31`, and three Liguria stations ending `2024-12-31`).
- **Drainage area and metadata gaps:** `rr.metadata(...)` populates core
  `drainage_area_km2` for `137` of `144` stations (`6` MeteoIdro stations omit
  it, including the `4` lakes, `PIE-001032-901`, and `PIE-001309-900`, plus the
  FLORA-only station `PIE-006037-700`). For `PIE-004233-901` (Andonno Gesso),
  whose 2025 era omits `superficie_bacino`, RivRetrieve retains `213.0 km2` from
  the prior published era. For `PIE-006037-700`, `water_body_name` and
  `elevation_m` remain `null` because the FLORA table publishes only the
  combined label `"Orba a Casalcermelli"`. Passing `extra=True` exposes the
  verbatim native columns across `meteoidro`, `rischi_naturali`, and `flora`
  together with `source_scopes` (qualifying the colliding `comune` column as
  `meteoidro.comune` and `flora.comune`).

## Terms and citation

Arpa Piemonte releases its open data under
**Creative Commons Attribuzione 4.0 Internazionale (CC BY 4.0)**
([arpa.piemonte.it/note-legali](https://www.arpa.piemonte.it/note-legali),
[creativecommons.org/licenses/by/4.0/deed.it](https://creativecommons.org/licenses/by/4.0/deed.it)).
Both `rr.describe("it_piemonte")` and `result.provenance` expose the verbatim
licence and citation string (`Fonte: Arpa Piemonte - www.arpa.piemonte.it`). The
FLORA/RESBA `Portate_al_colmo` dataset on the Geoportale is also published under
CC BY 4.0 (with sui generis database rights waived where applicable; licence PDF:
[licenzaCCBY4.0_Geoportale_Arpa_Piemonte.pdf](https://webgis.arpa.piemonte.it/w-metadoc/_Licenze/licenzaCCBY4.0_Geoportale_Arpa_Piemonte.pdf))
and specifies the Geoportale attribution `Arpa Piemonte - Geoportale`.

Suggested citation (for MeteoIdro and real-time data):

> Fonte: Arpa Piemonte - www.arpa.piemonte.it (CC BY 4.0, https://creativecommons.org/licenses/by/4.0/deed.it).

Suggested citation (when using FLORA/RESBA `discharge_annual_peak`):

> Arpa Piemonte - Geoportale, Portate al colmo (CC BY 4.0, https://creativecommons.org/licenses/by/4.0/deed.it).

## Sources

Publisher portals, APIs, guides, and legal terms checked on 2026-12-18:

- [Arpa Piemonte Open Data](https://www.arpa.piemonte.it/scheda-informativa/open-data)
  and [MeteoIdro API documentation](https://utility.arpa.piemonte.it/docs/)
  (`https://utility.arpa.piemonte.it/meteoidro/`): measurement points, station eras,
  sensors, daily observations, and monthly/annual discharge summaries.
- [Arpa Piemonte Rischi Naturali real-time GeoJSON](https://www.arpa.piemonte.it/rischi_naturali/data/tr/sensors.geojson):
  station registry (`sensors.geojson`) and rolling hourly hydrometric feeds
  (`idro/{id9}.geojson`).
- [Portate al colmo (FLORA/RESBA)](https://www.arpa.piemonte.it/dato/portate-al-colmo)
  and Geoportale ArcGIS MapServer
  (`https://webgis.arpa.piemonte.it/server/rest/services/meteorologia_clima/Portate_al_colmo/MapServer`):
  annual maximum instantaneous flood peak catalogue (`1926` to `2022`).
- [Legal notices](https://www.arpa.piemonte.it/note-legali),
  [Geoportale CC BY 4.0 licence PDF](https://webgis.arpa.piemonte.it/w-metadoc/_Licenze/licenzaCCBY4.0_Geoportale_Arpa_Piemonte.pdf),
  and [CC BY 4.0 deed](https://creativecommons.org/licenses/by/4.0/deed.it).
- Official reading guides:
  [Hydrological historical data guide (PDF)](https://www.arpa.piemonte.it/rischi_naturali/document/Guida_alla_lettura_dati_idrologici_-_Banca_Dati_Storica.pdf),
  [Meteorological historical data guide (PDF)](https://www.arpa.piemonte.it/rischi_naturali/document/Guida_alla_lettura_dati_meteo_-_Banca_Dati_Storica.pdf),
  and [Real-time data guide (PDF)](https://www.arpa.piemonte.it/rischi_naturali/document/Guida_alla_lettura_dei_dati_dati_in_tempo_reale.pdf).

The station count (`144`) and variant count (`25`) describe the packaged catalogue
snapshot (`2026-12-18`). Live example outputs were checked on `2026-12-18`. A
successful example retrieval does not guarantee continuous coverage across other
dates, stations, or series. The
[private verification archive](https://github.com/RivRetrieve/verification-evidence#readme)
retains the captured inputs and verification commands.
